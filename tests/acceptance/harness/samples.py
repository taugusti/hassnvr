"""Sample videos for the acceptance test: each camera gets its own background colour (so a test can check
that a picture belongs to the right camera) and a white "person" box that moves across the picture (so
consecutive pictures differ). H.264, 10 fps, key frame every 2 s – like the real cameras' settings."""
import os
import subprocess

COLOURS = {"blue": "0x1f4fbf", "green": "0x1f9f3f", "red": "0xbf2f2f", "grey": "0x7f7f7f", "purple": "0x8f2fbf",
           "orange": "0xdf8f1f", "cyan": "0x1fbfbf"}


def make(out_dir: str, name: str, colour: str, seconds: int = 30, size: str = "640x360") -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{name}.mp4")
    if os.path.exists(path):
        return path
    w, h = size.split("x")
    subprocess.run([
        "/usr/bin/ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"color=c={COLOURS[colour]}:s={size}:r=10:d={seconds}",
        "-f", "lavfi", "-i", f"color=c=white:s=60x120:r=10:d={seconds}",
        "-filter_complex", f"[0][1]overlay=x='mod(t*60,{int(w)-60})':y={int(h)//2-60}",
        "-c:v", "libx264", "-preset", "veryfast", "-g", "20", "-keyint_min", "20", "-sc_threshold", "0",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", path], check=True)
    return path
