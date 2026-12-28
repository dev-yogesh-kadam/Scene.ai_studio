"""The face finder, run by faces.py in the vision environment (.venv-vision: OpenCV and numpy, scripts/install_vision.py),
never imported by the studio. Reads {"model", "images"} as JSON on stdin and writes {"faces": [[[x, y, w, h, score,
kind], ...] or null for each image]} on stdout, in each image's pixels.

Two finders, both on this machine with no network: OpenCV's YuNet (a small neural network, MIT; faces turned towards
the camera or half turned) and OpenCV's own Haar cascade for faces in profile, both ways round (it comes inside the
OpenCV package). Both work on black-and-white pictures, which a colour-of-skin test can't."""

import json
import sys

import cv2
import numpy as np

YUNET_SCORE = 0.6     # YuNet's own confidence a box is a face
PROFILE_NEIGHBOURS = 6


def faces_in(image, yunet, profile):
    h, w = image.shape[:2]
    found = []
    yunet.setInputSize((w, h))
    _, boxes = yunet.detect(image)
    for box in boxes if boxes is not None else []:
        x, y, bw, bh = (float(v) for v in box[:4])
        found.append([round(x), round(y), round(bw), round(bh), round(float(box[-1]), 3), "face"])
    if profile is not None:
        grey = cv2.equalizeHist(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
        side = max(24, w // 16)
        for flipped in (False, True):
            picture = cv2.flip(grey, 1) if flipped else grey
            for x, y, bw, bh in profile.detectMultiScale(picture, 1.1, PROFILE_NEIGHBOURS, minSize=(side, side)):
                x = w - x - bw if flipped else x
                found.append([int(x), int(y), int(bw), int(bh), 0.5, "profile"])
    return found


def main():
    job = json.load(sys.stdin)
    yunet = cv2.FaceDetectorYN.create(job["model"], "", (320, 320), YUNET_SCORE, 0.3, 50)
    cascade = getattr(getattr(cv2, "data", None), "haarcascades", "")
    profile = cv2.CascadeClassifier(cascade + "haarcascade_profileface.xml") if cascade else None
    if profile is not None and profile.empty():
        profile = None
    out = []
    for path in job["images"]:
        data = np.fromfile(path, dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        out.append(None if image is None else faces_in(image, yunet, profile))
    sys.stdout.write(json.dumps({"faces": out, "profile": profile is not None}))


if __name__ == "__main__":
    main()
