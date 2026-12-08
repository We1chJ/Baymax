#!/usr/bin/env python3
"""Plot the heart rates in a ROS bag against the true heart rate, as a line graph.

Draws /rppg/heart_rate and /mmwave/heart_rate over time, the fused heart rate
recomputed from them with FSM's 1-D Kalman filter (Method 2, copied below), the
fused value FSM published live while recording, and the true heart rate as a
dashed line. Each line's mean absolute error (MAE) is in the legend. Run on the
Pi (needs ROS for reading the bag):

    source /opt/ros/jazzy/setup.bash
    python3 ~/Baymax/scripts/plot_heart_rate.py ~/bags/rppg_mmwave_1
    python3 ~/Baymax/scripts/plot_heart_rate.py ~/bags/new_bag --true 72

Saves <bag name>_heart_rate.png in the current folder.
"""
import argparse
from pathlib import Path

import numpy as np

# --- Topics ---
PPG_HR = '/ppg/heart_rate'
RPPG_HR = '/rppg/heart_rate'
MMWAVE_HR = '/mmwave/heart_rate'
MMWAVE_DISTANCE = '/mmwave/distance'
LIVE_FUSED = '/fsm/fused_heart_rate'
READ_TOPICS = [PPG_HR, RPPG_HR, MMWAVE_HR, MMWAVE_DISTANCE, LIVE_FUSED]

# --- Kalman filter settings, copied from FSM.py (keep in step) ---
MAX_AGE = 3.0
HR_SIGMA = {PPG_HR: 3.0, MMWAVE_HR: 7.0, RPPG_HR: 8.0}
HR_RANGE = (40, 180)
MMWAVE_RANGE_CM = (40, 150)
KF_Q = 1.0
KF_GATE = 3.0
KF_RESET_SEC = 10.0
KF_STEP_SEC = 1.0  # FSM runs fuse_heart_rate() once a second

# --- True heart rate per recording (bag folder name) ---
BAGS = {
    'rppg_mmwave_1': {
        'true_bpm': 67.0,  # average over the recording, from an Apple Watch
        'note': 'mmWave was mostly 23-29 cm (under its 40 cm minimum) but 40 cm at ~2-6 s, where Kalman '
                'took its wrong ~115 and held it until resetting at 15 s.\n'
                'Live Method 1 had the distance-unit bug and never used mmWave.',
    },
}


def read_bag(path: str) -> dict:
    """Return {topic: (seconds since the first message, values)} for READ_TOPICS in the bag."""
    import rosbag2_py
    from rclpy.serialization import deserialize_message
    from std_msgs.msg import Float32

    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=path, storage_id='mcap'),
                rosbag2_py.ConverterOptions('cdr', 'cdr'))
    reader.set_filter(rosbag2_py.StorageFilter(topics=READ_TOPICS))

    raw = {topic: [] for topic in READ_TOPICS}
    while reader.has_next():
        topic, data, stamp_ns = reader.read_next()
        raw[topic].append((stamp_ns, deserialize_message(data, Float32).data))

    stamps = [ns for msgs in raw.values() for ns, _ in msgs]
    start = min(stamps) if stamps else 0
    return {topic: (np.array([(ns - start) / 1e9 for ns, _ in msgs]),
                    np.array([value for _, value in msgs]))
            for topic, msgs in raw.items()}


def kalman_fused(series: dict):
    """
    Recompute the fused heart rate with FSM's 1-D Kalman filter (Method 2), once a second.

    Same steps as FSM.fuse_heart_rate(): predict (the estimate gets less sure with time), then update
    with each new, in-range reading (rejecting ones more than KF_GATE sigma off), and
    restart if nothing is accepted for KF_RESET_SEC. Returns (times, BPM).
    """
    events = sorted((t, topic, v) for topic, (ts, vs) in series.items() for t, v in zip(ts, vs))
    if not events:
        return np.array([]), np.array([])

    latest, used = {}, {}         # topic -> (value, time); topic -> time of last used reading
    x, P, t_kf, last_accept = None, 0.0, 0.0, 0.0
    out_t, out_x = [], []
    i, now = 0, events[0][0]
    while now <= events[-1][0] + KF_STEP_SEC:
        while i < len(events) and events[i][0] <= now:  # readings that arrived by now
            t, topic, v = events[i]
            latest[topic] = (v, t)
            i += 1

        if x is not None:  # predict
            P += KF_Q * (now - t_kf)
            t_kf = now

        distance, when = latest.get(MMWAVE_DISTANCE, (0, -1e9))
        distance = distance if now - when <= MAX_AGE else 0
        for topic, sigma in HR_SIGMA.items():
            z, when = latest.get(topic, (0, -1e9))
            if when <= used.get(topic, -1e9) or now - when > MAX_AGE:
                continue
            used[topic] = when
            if not HR_RANGE[0] <= z <= HR_RANGE[1]:
                continue
            if topic == MMWAVE_HR and not MMWAVE_RANGE_CM[0] <= distance <= MMWAVE_RANGE_CM[1]:
                continue
            R = sigma ** 2
            if x is None:  # update (first reading: start from it)
                x, P, t_kf, last_accept = z, R, now, now
                continue
            y, S = z - x, P + R
            if y * y > KF_GATE ** 2 * S:
                continue  # outlier
            K = P / S
            x, P, last_accept = x + K * y, (1 - K) * P, now

        if x is not None and now - last_accept > KF_RESET_SEC:
            x = None
        if x is not None:
            out_t.append(now)
            out_x.append(x)
        now += KF_STEP_SEC
    return np.array(out_t), np.array(out_x)


def plot(lines: list, true_bpm, title: str, note: str, out: str):
    """Draw each (label, times, BPM, style) line with its MAE, plus the true heart rate, and save it."""
    import matplotlib
    matplotlib.use('Agg')  # no screen needed
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 5.5))
    for label, t, bpm, style in lines:
        keep = np.asarray(bpm) > 0  # 0 means "no reading"
        t, bpm = np.asarray(t)[keep], np.asarray(bpm)[keep]
        if len(bpm) == 0:
            label += ' (no data)'
        elif true_bpm is not None:
            label += f'  MAE {np.mean(np.abs(bpm - true_bpm)):.1f} BPM, n={len(bpm)}'
        ax.plot(t, bpm, label=label, **style)

    if true_bpm is not None:
        ax.axhline(true_bpm, color='black', linestyle='--', linewidth=1.5,
                   label=f'True (Apple Watch avg): {true_bpm:.0f} BPM')

    ax.set_xlabel('Time since start of recording (s)')
    ax.set_ylabel('Heart rate (BPM)')
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    ax.legend(loc='upper right', fontsize=9)
    if note:
        fig.text(0.01, 0.01, note, fontsize=8, color='dimgray')
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(out, dpi=150)
    print(f'saved {out}')


def main():
    p = argparse.ArgumentParser(description='Plot heart rates in a ROS bag against the true value')
    p.add_argument('bag', help='bag folder, e.g. ~/bags/rppg_mmwave_1')
    p.add_argument('--true', type=float, help='true BPM (overrides the BAGS table)')
    p.add_argument('--out', help='output image (default: <bag name>_heart_rate.png)')
    args = p.parse_args()

    name = Path(args.bag).expanduser().resolve().name
    info = BAGS.get(name, {})
    true_bpm = args.true if args.true is not None else info.get('true_bpm')
    series = read_bag(str(Path(args.bag).expanduser()))
    kf_t, kf_bpm = kalman_fused({t: series[t] for t in HR_SIGMA.keys() | {MMWAVE_DISTANCE}})

    dot = dict(marker='o', markersize=3, linewidth=1.2)
    lines = [
        ('rPPG (camera)', *series[RPPG_HR], dict(color='tab:orange', **dot)),
        ('mmWave (radar)', *series[MMWAVE_HR], dict(color='tab:blue', **dot)),
        ('PPG (finger)', *series[PPG_HR], dict(color='tab:purple', **dot)),
        ('Fused, Method 1 weighted avg (live in FSM)', *series[LIVE_FUSED],
         dict(color='gray', linestyle=':', linewidth=1.8)),
        ('Fused, Method 2 Kalman (computed)', kf_t, kf_bpm, dict(color='tab:green', linewidth=2.5)),
    ]
    lines = [line for line in lines if len(line[1]) or line[0].startswith('Fused')]  # skip absent sensors
    plot(lines, true_bpm, title=f'Heart rate vs truth: {name}', note=info.get('note', ''),
         out=args.out or f'{name}_heart_rate.png')


if __name__ == '__main__':
    main()
