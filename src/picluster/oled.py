# SPDX-License-Identifier: AGPL-3.0-or-later
"""OLED status display configuration for Ubuntu nodes.

Embeds the piSysStatus script for deployment via cloud-init.
Displays system stats on UCTRONICS I2C OLED panels.
"""

from __future__ import annotations

# piSysStatus Python script - displays system info on I2C OLED
PI_STATUS_SCRIPT = '''#!/usr/bin/env python3
"""
Raspberry Pi System Status Display for UCTRONICS Pi Rack OLED
Displays: Temperature, Hostname, IP, CPU Load, Memory, Disk Space
"""

import time
import socket
import subprocess
import psutil
from pathlib import Path

from luma.core.interface.serial import i2c
from luma.oled.device import ssd1306
from luma.core.render import canvas
from PIL import ImageFont

# Display configuration
I2C_PORT = 1
I2C_ADDRESS = 0x3C  # Common address for UCTRONICS displays
DISPLAY_WIDTH = 128
DISPLAY_HEIGHT = 32  # UCTRONICS Pi Rack typically uses 128x32

# Refresh interval in seconds
REFRESH_INTERVAL = 2


def get_ip_address():
    """Get the primary IP address of the Pi."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "No IP"


def get_hostname():
    """Get the hostname of the Pi."""
    return socket.gethostname()


def get_cpu_temperature():
    """Get CPU temperature in Celsius."""
    try:
        temp_path = Path("/sys/class/thermal/thermal_zone0/temp")
        if temp_path.exists():
            temp = int(temp_path.read_text().strip()) / 1000.0
            return f"{temp:.1f}C"
    except Exception:
        pass

    # Fallback to vcgencmd
    try:
        result = subprocess.run(
            ["vcgencmd", "measure_temp"],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0:
            # Output is like "temp=45.0'C"
            temp_str = result.stdout.strip()
            temp = temp_str.replace("temp=", "").replace("'C", "")
            return f"{float(temp):.1f}C"
    except Exception:
        pass

    return "N/A"


def get_cpu_load():
    """Get CPU load percentage."""
    return f"{psutil.cpu_percent(interval=None):.0f}%"


def get_memory_usage():
    """Get memory usage percentage."""
    mem = psutil.virtual_memory()
    return f"{mem.percent:.0f}%"


def get_disk_usage():
    """Get disk usage percentage for root filesystem."""
    disk = psutil.disk_usage("/")
    return f"{disk.percent:.0f}%"


def create_display():
    """Initialize and return the OLED display device."""
    serial = i2c(port=I2C_PORT, address=I2C_ADDRESS)
    device = ssd1306(serial, width=DISPLAY_WIDTH, height=DISPLAY_HEIGHT)
    return device


def get_font(size=10):
    """Load a font, falling back to default if needed."""
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
    ]

    for font_path in font_paths:
        try:
            return ImageFont.truetype(font_path, size)
        except (IOError, OSError):
            continue

    # Fallback to default font
    return ImageFont.load_default()


def draw_status(device):
    """Draw system status on the OLED display."""
    font_small = get_font(10)
    font_medium = get_font(11)

    hostname = get_hostname()
    ip = get_ip_address()
    temp = get_cpu_temperature()
    cpu = get_cpu_load()
    mem = get_memory_usage()
    disk = get_disk_usage()

    with canvas(device) as draw:
        # Line 1: Hostname and Temperature
        draw.text((0, 0), f"{hostname}", font=font_medium, fill="white")
        draw.text((95, 0), f"{temp}", font=font_medium, fill="white")

        # Line 2: IP Address
        draw.text((0, 11), f"IP:{ip}", font=font_small, fill="white")

        # Line 3: CPU, Memory, Disk
        draw.text((0, 22), f"C:{cpu}", font=font_small, fill="white")
        draw.text((45, 22), f"M:{mem}", font=font_small, fill="white")
        draw.text((93, 22), f"D:{disk}", font=font_small, fill="white")


def draw_status_64(device):
    """Draw system status on 128x64 OLED display (alternative layout)."""
    font_small = get_font(10)
    font_medium = get_font(12)

    hostname = get_hostname()
    ip = get_ip_address()
    temp = get_cpu_temperature()
    cpu = get_cpu_load()
    mem = get_memory_usage()
    disk = get_disk_usage()

    with canvas(device) as draw:
        # Line 1: Hostname
        draw.text((0, 0), f"Host: {hostname}", font=font_medium, fill="white")

        # Line 2: IP Address
        draw.text((0, 14), f"IP: {ip}", font=font_small, fill="white")

        # Line 3: Temperature
        draw.text((0, 26), f"Temp: {temp}", font=font_small, fill="white")

        # Line 4: CPU Load
        draw.text((0, 38), f"CPU: {cpu}  Mem: {mem}", font=font_small, fill="white")

        # Line 5: Disk
        draw.text((0, 50), f"Disk: {disk}", font=font_small, fill="white")


def main():
    """Main loop to update the display."""
    print("Initializing Pi Status Display...")
    print(f"I2C Port: {I2C_PORT}, Address: 0x{I2C_ADDRESS:02X}")

    try:
        device = create_display()
        print(f"Display initialized: {DISPLAY_WIDTH}x{DISPLAY_HEIGHT}")
    except Exception as e:
        print(f"Error initializing display: {e}")
        print("\\nTroubleshooting tips:")
        print("1. Enable I2C: sudo raspi-config -> Interface Options -> I2C")
        print("2. Check I2C address: sudo i2cdetect -y 1")
        print("3. Install dependencies: pip install -r requirements.txt")
        return 1

    # Initialize CPU percentage measurement
    psutil.cpu_percent(interval=None)

    print("Starting display loop (Ctrl+C to stop)...")

    try:
        while True:
            if DISPLAY_HEIGHT == 64:
                draw_status_64(device)
            else:
                draw_status(device)
            time.sleep(REFRESH_INTERVAL)
    except KeyboardInterrupt:
        print("\\nShutting down...")
        device.cleanup()

    return 0


if __name__ == "__main__":
    exit(main())
'''

# Requirements for piSysStatus
PI_STATUS_REQUIREMENTS = '''luma.oled>=3.8.0
luma.core>=2.3.0
psutil>=5.9.0
Pillow>=9.0.0
'''

# Systemd service file for piSysStatus
PI_STATUS_SERVICE = '''[Unit]
Description=Pi System Status OLED Display
After=network.target multi-user.target
# Wait for I2C to be available (requires reboot after first cloud-init)
ConditionPathExists=/dev/i2c-1
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
User=root
WorkingDirectory=/opt/pi-status
ExecStartPre=/bin/sleep 10
ExecStart=/opt/pi-status/venv/bin/python /opt/pi-status/pi_status.py
Restart=on-failure
RestartSec=30

[Install]
WantedBy=multi-user.target
'''


def get_oled_cloud_init_files() -> list[dict]:
    """Get cloud-init write_files entries for OLED setup.

    Returns:
        List of cloud-init file definitions
    """
    return [
        {
            "path": "/opt/pi-status/pi_status.py",
            "permissions": "0755",
            "content": PI_STATUS_SCRIPT,
        },
        {
            "path": "/opt/pi-status/requirements.txt",
            "permissions": "0644",
            "content": PI_STATUS_REQUIREMENTS,
        },
        {
            "path": "/etc/systemd/system/pi-status.service",
            "permissions": "0644",
            "content": PI_STATUS_SERVICE,
        },
        {
            # Ensure i2c-dev module loads at boot
            "path": "/etc/modules-load.d/i2c.conf",
            "permissions": "0644",
            "content": "i2c-dev\n",
        },
    ]


def get_oled_cloud_init_packages() -> list[str]:
    """Get packages required for OLED support.

    Returns:
        List of apt package names
    """
    return [
        "python3-pip",
        "python3-venv",
        "python3-dev",
        "i2c-tools",
        "libfreetype-dev",  # Named libfreetype6-dev on older Ubuntu
        "libjpeg-dev",
        "libopenjp2-7",
        "fonts-dejavu",
    ]


def get_oled_cloud_init_bootcmd() -> list[str]:
    """Get boot commands to enable I2C.

    Returns:
        List of boot commands
    """
    return [
        # Enable I2C in config.txt if not already enabled
        "grep -q 'dtparam=i2c_arm=on' /boot/firmware/config.txt || echo 'dtparam=i2c_arm=on' >> /boot/firmware/config.txt",
        # Load i2c-dev module
        "modprobe i2c-dev || true",
    ]


def get_oled_cloud_init_runcmd() -> list[str]:
    """Get run commands to set up OLED service.

    Returns:
        List of run commands
    """
    return [
        # Create virtual environment
        "python3 -m venv /opt/pi-status/venv",
        # Install Python dependencies
        "/opt/pi-status/venv/bin/pip install --upgrade pip",
        "/opt/pi-status/venv/bin/pip install -r /opt/pi-status/requirements.txt",
        # Reload systemd and enable service
        "systemctl daemon-reload",
        "systemctl enable pi-status.service",
        # Reboot to enable I2C hardware (dtparam changes require reboot)
        # The pi-status service will start automatically after reboot
        "reboot",
    ]
