#!/usr/bin/env python3
"""Plot the heart rates in a ROS bag against the true heart rate, as a line graph.

Draws /ppg, /rppg and /mmwave heart rates over time, the fused heart rate
recomputed from them with FSM's old weighted average (Method 1) and its 1-D Kalman
filter (Method 2), both copied below, the fused value FSM published live (if the bag
has it), and the true heart rate as a dashed line: Apple Watch readings, or one
average. Each line's mean absolute error (MAE) is in the legend. Run on the
Pi (needs ROS for reading the bag):

    source /opt/ros/jazzy/setup.bash
    python3 ~/Baymax/scripts/plot_heart_rate.py ~/bags/rppg_mmwave_1
    python3 ~/Baymax/scripts/plot_heart_rate.py ~/bags/new_bag --true 72

Saves <bag name>_heart_rate.png in the current folder.
"""
import argparse
from datetime import datetime
from pathlib import Path

import numpy as np

# --- Topics ---
PPG_HR = '/ppg/heart_rate'
RPPG_HR = '/rppg/heart_rate'
MMWAVE_HR = '/mmwave/heart_rate'
MMWAVE_DISTANCE = '/mmwave/distance'
LIVE_FUSED = '/fsm/fused_heart_rate'
READ_TOPICS = [PPG_HR, RPPG_HR, MMWAVE_HR, MMWAVE_DISTANCE, LIVE_FUSED]

# --- Fusion settings, copied from FSM.py (keep in step) ---
MAX_AGE = 3.0
HR_SIGMA = {PPG_HR: 3.0, MMWAVE_HR: 7.0, RPPG_HR: 8.0}
HR_RANGE = (40, 180)
OUTLIER_BPM = 15
MMWAVE_RANGE_CM = (40, 150)
KF_Q = 1.0
KF_GATE = 3.0
KF_RESET_SEC = 10.0
KF_STEP_SEC = 1.0  # FSM runs fuse_heart_rate() once a second

# --- True heart rate per recording (bag folder name) ---
# 'true_bpm': one average for the whole recording, or
# 'watch': Apple Watch readings, oldest first, as (HH:MM:SS, BPM), the HKQuantityTypeIdentifierHeartRate
#          records' startDate from the iPhone's Health export (export.xml).
BAGS = {
    'rppg_mmwave_1': {
        'true_bpm': 67.0,  # average over the recording, from an Apple Watch
        'note': 'mmWave was mostly 23-29 cm (under its 40 cm minimum) but 40 cm at ~2-6 s, where Kalman '
                'took its wrong ~115 and held it until resetting at 15 s.\n'
                'Live Method 1 had the distance-unit bug and never used mmWave.',
    },
    'jack_calm_20261208_201112': {
        'watch': [('20:10:05', 74), ('20:11:51', 72), ('20:11:56', 70),
                  ('20:12:01', 68), ('20:12:06', 68), ('20:12:11', 68), ('20:12:15', 68),
                  ('20:12:17', 67), ('20:12:24', 66), ('20:12:30', 65), ('20:12:36', 65),
                  ('20:13:49', 68)],
        'note': 'Jack, calm. Truth: Apple Watch readings (exact times from the Health export), linearly '
                'interpolated for MAE; after the last one (20:13:49) it is held.\n'
                'Left out: the readings from 20:14:25 on (90, 84, ...), after the recording ended at 20:14:09.',
    },
    'jack_pushup_20261208_201956': {
        'watch': [('20:19:58', 109), ('20:20:03', 106), ('20:20:08', 105), ('20:20:10', 104),
                  ('20:20:18', 97), ('20:20:20', 96), ('20:20:28', 87), ('20:20:30', 88),
                  ('20:20:35', 85), ('20:20:43', 78), ('20:21:55', 73)],
        'note': 'Jack, right after push-ups. Truth: Apple Watch readings (exact times from the Health '
                'export), linearly interpolated for MAE.\n'
                'Left out: 90.5 at 20:21:57, the average of an HRV reading that ran to 20:22:54, mostly '
                'after the recording ended at 20:22:09.',
    },
}


def read_bag(path: str):
    """Return ({topic: (seconds since the first message, values)} for READ_TOPICS, first stamp in ns)."""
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
            for topic, msgs in raw.items()}, start


def watch_truth(readings: list, start_ns: int):
    """Return (seconds since start_ns, BPM) for Apple Watch readings given as (HH:MM:SS, BPM), oldest first."""
    day = datetime.fromtimestamp(start_ns / 1e9)  # the Pi's local time, as the watch shows
    t = []
    for hhmmss, _ in readings:
        hour, minute, second = map(int, hhmmss.split(':'))
        t.append(day.replace(hour=hour, minute=minute, second=second, microsecond=0).timestamp()
                 - start_ns / 1e9)
    return np.array(t), np.array([bpm for _, bpm in readings], dtype=float)


def weighted_avg_fused(series: dict):
    """
    Recompute the fused heart rate with FSM's old weighted average (Method 1), once a second.

    Same steps as the commented-out Method 1 in FSM.fuse_heart_rate(): take each sensor's
    latest reading if under MAX_AGE s old, drop out-of-range ones (and mmWave outside
    MMWAVE_RANGE_CM), drop any more than OUTLIER_BPM from the middle of three, then
    average the rest weighted by 1/sigma^2. No memory between steps. Returns (times, BPM).
    """
    def fresh(topic, now):
        ts, vs = series[topic]
        i = np.searchsorted(ts, now, side='right') - 1
        return vs[i] if i >= 0 and now - ts[i] <= MAX_AGE else 0

    ends = [ts[-1] for ts, _ in series.values() if len(ts)]
    out_t, out_x = [], []
    for now in np.arange(0, max(ends, default=-1) + KF_STEP_SEC, KF_STEP_SEC):
        readings = {topic: fresh(topic, now) for topic in HR_SIGMA}
        if not MMWAVE_RANGE_CM[0] <= fresh(MMWAVE_DISTANCE, now) <= MMWAVE_RANGE_CM[1]:
            readings[MMWAVE_HR] = 0
        readings = {t: hr for t, hr in readings.items() if HR_RANGE[0] <= hr <= HR_RANGE[1]}
        if len(readings) >= 3:
            middle = float(np.median(list(readings.values())))
            readings = {t: hr for t, hr in readings.items() if abs(hr - middle) <= OUTLIER_BPM}
        if readings:
            weights = {t: 1 / HR_SIGMA[t] ** 2 for t in readings}
            out_t.append(now)
            out_x.append(sum(weights[t] * hr for t, hr in readings.items()) / sum(weights.values()))
    return np.array(out_t), np.array(out_x)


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


def plot(lines: list, truth, title: str, note: str, out: str):
    """
    Draw each (label, times, BPM, style) line with its MAE, plus the true heart rate, and save it.

    truth is None, a single BPM, or (times, BPM) Apple Watch readings (MAE against a line through them).
    """
    import matplotlib
    matplotlib.use('Agg')  # no screen needed
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 5.5))
    for label, t, bpm, style in lines:
        keep = np.asarray(bpm) > 0  # 0 means "no reading"
        t, bpm = np.asarray(t)[keep], np.asarray(bpm)[keep]
        if truth is not None and len(bpm):
            true_at_t = np.interp(t, *truth) if isinstance(truth, tuple) else truth
            label += f'  MAE {np.mean(np.abs(bpm - true_at_t)):.1f} BPM, n={len(bpm)}'
        ax.plot(t, bpm, label=label, **style)

    if isinstance(truth, tuple):
        ax.plot(*truth, color='black', linestyle='--', linewidth=1.5, marker='s', markersize=5,
                label='True (Apple Watch readings)')
    elif truth is not None:
        ax.axhline(truth, color='black', linestyle='--', linewidth=1.5,
                   label=f'True (Apple Watch avg): {truth:.0f} BPM')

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
    series, start_ns = read_bag(str(Path(args.bag).expanduser()))
    if args.true is not None:
        truth = args.true
    elif 'watch' in info:
        truth = watch_truth(info['watch'], start_ns)
    else:
        truth = info.get('true_bpm')
    sensors = {t: series[t] for t in HR_SIGMA.keys() | {MMWAVE_DISTANCE}}
    kf_t, kf_bpm = kalman_fused(sensors)
    avg_t, avg_bpm = weighted_avg_fused(sensors)

    dot = dict(marker='o', markersize=3, linewidth=1.2)
    lines = [
        ('rPPG (camera)', *series[RPPG_HR], dict(color='tab:orange', **dot)),
        ('mmWave (radar)', *series[MMWAVE_HR], dict(color='tab:blue', **dot)),
        ('PPG (finger)', *series[PPG_HR], dict(color='tab:purple', **dot)),
        ('Fused, live in FSM', *series[LIVE_FUSED], dict(color='gray', linestyle=':', linewidth=1.8)),
        ('Fused, Method 1 weighted avg (computed)', avg_t, avg_bpm, dict(color='tab:red', linewidth=2.5)),
        ('Fused, Method 2 Kalman (computed)', kf_t, kf_bpm, dict(color='tab:green', linewidth=2.5)),
    ]
    lines = [line for line in lines if len(line[1])]  # skip topics not in the bag
    plot(lines, truth, title=f'Heart rate vs truth: {name}', note=info.get('note', ''),
         out=args.out or f'{name}_heart_rate.png')


if __name__ == '__main__':
    main()
