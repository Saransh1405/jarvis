"""Takes one recording apart, in a process of its own: a broken or hostile file can only stop this, not Jarvis.

python recording.py <file> <mov, mp3, ...> <folder> <most seconds>  ->  {"seconds": 65.2, "video": true, "sound": [["0.mp3", 0.0]], "stills": ["0.jpg"]}

sound = what is heard, small and in pieces, with where each starts. stills = pictures from a video, four on each sheet,
each with its time. A recording that is too long gives only {"too_long": true}, and one that can't be opened {"broken": true}.
"""

import json
import resource
import sys
from array import array
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFont

RATE = 16_000
PIECE = 15 * 60  # seconds; speakers can be told apart in up to 15 minutes at once
LOOK_FOR_A_PAUSE = 30  # before the end of a piece, so that no word is cut in two
MOST_STILLS = 12
STILL_EVERY = 2  # seconds, in a short video
ON_A_SHEET = 4
SIDE = 640  # of one still
MOST_PIXELS = 36_000_000  # 8K


class TooLong(Exception):
    pass


def opened(path: str, kind: str):
    """kind = one that our own code found in the file. Never a playlist, which could point elsewhere."""
    return av.open(path, format=kind)


def clock(seconds: float) -> str:
    whole = int(seconds)
    hours, minutes = whole // 3600, whole // 60 % 60
    return f"{hours}:{minutes:02}:{whole % 60:02}" if hours else f"{minutes}:{whole % 60:02}"


def picture_stream(source):
    """Not the cover of a song, which is also a video stream."""
    return next((s for s in source.streams.video if not s.disposition & av.stream.Disposition.attached_pic), None)


class Sound:
    """Writes what is heard as small files of speech quality."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self.pieces: list[list] = []
        self._out = self._stream = None
        self._samples = 0  # so far, in all
        self._began = 0
        self._loud = 0  # the usual loudness in this piece

    @property
    def seconds(self) -> float:
        return self._samples / RATE

    def add(self, frame) -> None:
        if self._out is None:
            name = f"{len(self.pieces)}.mp3"
            self._out = av.open(str(self._folder / name), "w", format="mp3")
            self._stream = self._out.add_stream("libmp3lame", rate=RATE, layout="mono")
            self._stream.cctx.bit_rate = 32_000
            self._began, self._loud = self._samples, 0
            self.pieces.append([name, round(self._samples / RATE, 2)])
        heard = array("h")
        heard.frombytes(bytes(frame.planes[0])[: frame.samples * 2])
        loud = sum(map(abs, heard[::32])) // max(len(heard[::32]), 1)
        frame.pts = None
        self._out.mux(self._stream.encode(frame))
        self._samples += frame.samples
        self._loud = (self._loud * 99 + loud) // 100 if self._loud else loud
        length = (self._samples - self._began) / RATE
        if length >= PIECE - 1 or (length >= PIECE - LOOK_FOR_A_PAUSE and loud * 5 < self._loud):
            self.close()

    def close(self) -> None:
        if self._out is not None:
            self._out.mux(self._stream.encode(None))
            self._out.close()
            self._out = None


def listen(path: str, kind: str, folder: Path, most: float) -> Sound:
    sound = Sound(folder)
    with opened(path, kind) as source:
        if source.streams.audio:
            stream = source.streams.audio[0]
            resampler = av.AudioResampler(format="s16p", layout="mono", rate=RATE, frame_size=RATE // 5)
            for packet in source.demux(stream):
                try:
                    frames = packet.decode()
                except av.InvalidDataError:
                    continue  # a damaged spot
                for frame in frames:
                    for part in resampler.resample(frame):
                        sound.add(part)
                    if sound.seconds > most:
                        raise TooLong
            for part in resampler.resample(None):
                sound.add(part)
        sound.close()
    return sound


def still(source, stream, at: float):
    """(its real time, the picture) at or a little before a moment."""
    source.seek(max(int(at / stream.time_base), 0) + (stream.start_time or 0), stream=stream)
    found = None
    for tried, frame in enumerate(source.decode(stream)):
        found = frame
        if frame.time is None or frame.time >= at or tried > 300:
            break
    if found is None:
        return None
    if found.width * found.height > MOST_PIXELS:
        raise ValueError("too large")
    scale = min(SIDE / max(found.width, found.height), 1)
    # Even sizes, which every picture format can be shrunk to.
    small = found.reformat(width=max(int(found.width * scale) // 2 * 2, 2), height=max(int(found.height * scale) // 2 * 2, 2), format="rgb24")
    image = small.to_image()
    if turn := getattr(found, "rotation", 0):  # a phone held upright saves the picture on its side
        image = image.rotate(turn, expand=True)
    began = float((stream.start_time or 0) * stream.time_base)
    return max((found.time or 0) - began, 0), image


def look(path: str, kind: str, folder: Path, seconds: float) -> list[str]:
    stills = []
    with opened(path, kind) as source:
        stream = picture_stream(source)
        stream.cctx.thread_type = "AUTO"
        count = min(max(int(seconds // STILL_EVERY), 1), MOST_STILLS)
        for n in range(count):
            try:
                found = still(source, stream, seconds * (n + 0.5) / count)
            except av.FFmpegError:
                continue
            if found and not (stills and stills[-1][0] == found[0]):
                stills.append(found)
    names = []
    for first in range(0, len(stills), ON_A_SHEET):
        some = stills[first : first + ON_A_SHEET]
        width, height = max(i.width for _, i in some), max(i.height for _, i in some)
        across = min(len(some), 2)
        sheet = Image.new("RGB", (width * across, height * -(-len(some) // across)), "black")
        draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(max(width // 16, 16))
        for n, (at, image) in enumerate(some):
            x, y = n % across * width, n // across * height
            sheet.paste(image, (x, y))
            box = draw.textbbox((x + 8, y + 8), clock(at), font=font)
            draw.rectangle((box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6), fill="black")
            draw.text((x + 8, y + 8), clock(at), font=font, fill="white")
        names.append(f"{len(names)}.jpg")
        sheet.save(folder / names[-1], "JPEG", quality=82)
    return names


def take_apart(path: str, kind: str, folder: Path, most: float) -> dict:
    with opened(path, kind) as source:
        said = float(source.duration / av.time_base) if source.duration else 0.0  # a browser's own recordings don't say
        video = picture_stream(source) is not None
        if not video and not source.streams.audio:
            raise ValueError("nothing in it")
    if said > most + 1:
        raise TooLong
    sound = listen(path, kind, folder, most + 1)
    if not said and video:
        with opened(path, kind) as source:
            stream = picture_stream(source)
            times = [float(p.pts * p.time_base) for p in source.demux(stream) if p.pts is not None]
            said = max(times, default=0) - min(times, default=0)
            if said > most + 1:
                raise TooLong
    seconds = max(said, sound.seconds)
    return {"seconds": round(seconds, 2), "video": video, "sound": sound.pieces, "stills": look(path, kind, folder, seconds) if video else []}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    try:
        answer = take_apart(sys.argv[1], sys.argv[2], Path(sys.argv[3]), float(sys.argv[4]))
    except TooLong:
        answer = {"too_long": True}
    except Exception:  # damaged files fail in many ways
        answer = {"broken": True}
    print(json.dumps(answer))
