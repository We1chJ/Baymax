# ppg_node.py
import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool, Float32, UInt8

from HealthBot.ppg_receiver import Ppg, FINGER, STATUS   # your file, unchanged


class PpgNode(Node):
    def __init__(self):
        super().__init__("ppg")
        self.declare_parameter("port", 5008)
        self.declare_parameter("min_confidence", 50)
        self.declare_parameter("csv", "")             # optional log file path

        port = self.get_parameter("port").value
        csv_path = self.get_parameter("csv").value or None
        self.ppg = Ppg(port, csv_path)                # starts its own UDP thread

        self.hr_pub = self.create_publisher(Float32, "ppg/heart_rate", 10)
        self.spo2_pub = self.create_publisher(Float32, "ppg/spo2", 10)
        self.conf_pub = self.create_publisher(UInt8, "ppg/confidence", 10)
        self.finger_pub = self.create_publisher(Bool, "ppg/finger", 10)

        self.last_seq = None
        self.last_status = None
        self.create_timer(0.05, self.poll)            # ESP32 sends every 250 ms
        self.create_timer(1.0, self.watchdog)
        self.get_logger().info(f"listening for PPG packets on UDP {port}")

    def poll(self):
        r = self.ppg.reading()
        if r is None or r["seq"] == self.last_seq:
            return                                    # nothing new
        self.last_seq = r["seq"]

        finger = r["status"] == FINGER
        self.finger_pub.publish(Bool(data=finger))
        if r["status"] != self.last_status:
            self.get_logger().info(f"sensor: {STATUS.get(r['status'], r['status'])}")
            self.last_status = r["status"]

        min_conf = self.get_parameter("min_confidence").value
        if finger and r["confidence"] >= min_conf and r["heart_rate"] > 0:
            self.hr_pub.publish(Float32(data=float(r["heart_rate"])))
            self.conf_pub.publish(UInt8(data=r["confidence"]))
            if r["oxygen"] > 0:
                self.spo2_pub.publish(Float32(data=float(r["oxygen"])))

    def watchdog(self):
        if self.ppg.reading() is None:
            self.get_logger().warn("no packets from ESP32 - is it on the network?",
                                   throttle_duration_sec=10.0)


def main():
    rclpy.init()
    node = PpgNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()