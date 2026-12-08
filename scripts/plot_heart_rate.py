#!/usr/bin/env python3
"""Plot the heart rates in a ROS bag against the true heart rate, as a line graph.

Draws /rppg/heart_rate, /mmwave/heart_rate and /fsm/fused_heart_rate over time,
the true heart rate as a dashed line, and each sensor's mean absolute error (MAE)
in the legend. Run on the Pi (needs ROS for reading the bag):

    source /opt/ros/jazzy/setup.bash
    python3 ~/Baymax/scripts/plot_heart_rate.py ~/bags/rppg_mmwave_1
    python3 ~/Baymax/scripts/plot_heart_rate.py ~/bags/new_bag --true 72

Saves <bag name>_heart_rate.png in the current folder.
"""
import argparse
from pathlib import Path

import numpy as np

# --- Topics to plot: topic -> (label, colour, line width) ---
TOPICS = {
    '/rppg/heart_rate': ('rPPG (camera)', 'tab:orange', 1.2),
    '/mmwave/heart_rate': ('mmWave (radar)', 'tab:blue', 1.2),
    '/fsm/fused_heart_rate': ('Fused (FSM)', 'tab:green', 2.5),
}

# --- True heart rate per recording (bag folder name) ---
BAGS = {
    'rppg_mmwave_1': {
        'true_bpm': 67.0,  # average over the recording, from an Apple Watch
        'note': 'Live fused value ignored mmWave here (distance unit bug, fixed later); '
                'mmWave was at 28 cm, under its 40 cm minimum.',
    },
}


def read_bag(path: str) -> dict:
    """Return {topic: (seconds since the first message, BPM values)} for TOPICS in the bag."""
    import rosbag2_py
    from rclpy.serialization import deserialize_message
    from std_msgs.msg import Float32

    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=path, storage_id='mcap'),
                rosbag2_py.ConverterOptions('cdr', 'cdr'))
    reader.set_filter(rosbag2_py.StorageFilter(topics=list(TOPICS)))

    raw = {topic: [] for topic in TOPICS}
    while reader.has_next():
        topic, data, stamp_ns = reader.read_next()
        raw[topic].append((stamp_ns, deserialize_message(data, Float32).data))

    stamps = [ns for msgs in raw.values() for ns, _ in msgs]
    start = min(stamps) if stamps else 0
    return {topic: (np.array([(ns - start) / 1e9 for ns, _ in msgs]),
                    np.array([bpm for _, bpm in msgs]))
            for topic, msgs in raw.items()}


def plot(series: dict, true_bpm, title: str, note: str, out: str):
    """Draw each topic's BPM over time with its MAE, plus the true heart rate, and save it."""
    import matplotlib
    matplotlib.use('Agg')  # no screen needed
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 5.5))
    for topic, (label, colour, width) in TOPICS.items():
        t, bpm = series.get(topic, ([], []))
        keep = np.asarray(bpm) > 0  # 0 means "no reading"
        t, bpm = np.asarray(t)[keep], np.asarray(bpm)[keep]
        if len(bpm) == 0:
            label += ' (no data)'
        elif true_bpm is not None:
            label += f'  MAE {np.mean(np.abs(bpm - true_bpm)):.1f} BPM, n={len(bpm)}'
        ax.plot(t, bpm, marker='o', markersize=3, color=colour, linewidth=width, label=label)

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
    fig.tight_layout(rect=(0, 0.04, 1, 1))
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
    plot(read_bag(str(Path(args.bag).expanduser())), true_bpm,
         title=f'Heart rate vs truth: {name}', note=info.get('note', ''),
         out=args.out or f'{name}_heart_rate.png')


if __name__ == '__main__':
    main()
