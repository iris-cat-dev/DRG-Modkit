"""Record only the bound Lab window. ffmpeg sees raw BGRX on stdin, never a screen device."""
import os
from pathlib import Path
import subprocess
import threading
import time

from commands.lab_files import check, safe
from core.mod import sha256


def encoder(path):
    if path is None:
        # shutil.which on older Windows Pythons implicitly searches the current directory first.
        name = 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg'
        paths = (Path(p.strip('"')) / name for p in os.get_exec_path())
        path = next((p for p in paths if p.is_absolute() and p.is_file() and os.access(str(p), os.X_OK)), None)
    check(path is not None and path.is_file() and (os.name != 'nt' or path.suffix.lower() == '.exe'),
          '未找到 ffmpeg，请用 --ffmpeg 指定可执行文件，或将 video 设为 false。')
    path = path.absolute()
    result = subprocess.run([str(path), '-hide_banner', '-encoders'], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    check(result.returncode == 0 and b'libx264' in result.stdout.split(), 'ffmpeg 不支持 libx264。')
    return path


class Recorder:
    def __init__(self, window, directory, executable, settings, origin, motion_frame=None):
        self.motion_frame = motion_frame
        self.window = window
        self.output = safe(directory / 'Video.mp4')
        self.fps = settings.get('fps', 15)
        crf = settings.get('crf', 20)
        self.origin = origin
        self.info = dict(file=self.output.name, fps=self.fps, crf=crf, samples=[], timing='vfr',
                         encoder=str(executable), encoder_sha256=sha256(executable))
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.failure = None
        self.thread = threading.Thread(target=self.record, daemon=True)
        source = (['-f', 'image2pipe', '-vcodec', 'png'] if motion_frame else
                  ['-f', 'rawvideo', '-pix_fmt', 'bgr0', '-s', '{}x{}'.format(*window.size)])
        command = [str(executable), '-nostdin', '-hide_banner', '-loglevel', 'error', '-n',
                   *source,
                   '-use_wallclock_as_timestamps', '1', '-framerate', str(self.fps), '-i', 'pipe:0',
                   '-an', '-vsync', 'vfr', '-vf', 'setpts=PTS-STARTPTS,pad=ceil(iw/2)*2:ceil(ih/2)*2',
                   '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', str(crf), '-pix_fmt', 'yuv420p',
                   '-movflags', '+faststart', str(self.output)]
        with safe(directory / 'Encoder.txt').open('xb') as errors:
            self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
        self.thread.start()

    def record(self):
        # Loading a level may stall PrintWindow. Keep the gap in the video, never queue stale frames.
        try:
            visible = False
            while not self.stop.is_set():
                next_sample = time.monotonic() + 1 / self.fps
                frame = self.motion_frame() if self.motion_frame else self.window.capture()
                captured = time.monotonic()
                if not visible:
                    visible = self.motion_frame is not None or any(any(frame[channel::4]) for channel in range(3))
                self.child.stdin.write(frame)
                self.info['samples'].append(round(captured - self.origin, 6))
                self.ready.set()
                self.stop.wait(next_sample - time.monotonic())
            check(visible, '整段录像仅有黑屏，请确认实验窗口支持 PrintWindow。')
        except Exception as error:
            self.failure = str(error)
        finally:
            self.ready.set()

    def check(self):
        check(self.failure is None, '录像中断：{}，请检查 Encoder.txt。'.format(self.failure))
        check(self.child.poll() is None, 'ffmpeg 提前退出，请检查 Encoder.txt。')

    def close(self):
        self.stop.set()
        self.thread.join(10)
        try:
            check(not self.thread.is_alive(), '读取窗口或写入视频超时。')
            self.child.stdin.close()
            try:
                self.child.wait(timeout=30)
            except subprocess.TimeoutExpired as error:
                raise ValueError('ffmpeg 封装超时。') from error
        finally:
            if self.child.poll() is None:
                self.child.kill()
                self.child.wait()
            self.info['exit_code'] = self.child.returncode
        check(self.failure is None, '录像中断：{}，请检查 Encoder.txt。'.format(self.failure))
        check(self.child.returncode == 0 and self.info['samples'] and safe(self.output).stat().st_size > 0,
              'ffmpeg 未正常生成录像，请检查 Encoder.txt。')
