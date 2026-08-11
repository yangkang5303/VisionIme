"""Webcam capture + simple object detection via OpenCV, feeding the scene to an LLM.

Default method "contour" needs no model and is fine for 'what objects are
roughly in view'. Optionally, a YOLOv8n ONNX model can be dropped into
models/ and selected via detection.method="yolo".
"""
import base64
import io


def capture_frame(config) -> tuple:
    """Return (ok, frame_or_error). If ok, frame is a BGR numpy array."""
    import cv2
    cap = cv2.VideoCapture(config["camera_index"])
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config["camera_width"])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config["camera_height"])
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        return False, "camera_read_failed"
    return True, frame


def detect_contours(frame, det_cfg):
    """Naive foreground detection: threshold->morph->contours. Returns labels list."""
    import cv2
    import numpy as np
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    # coarse background estimate via blur; highlight deviations
    blur = cv2.GaussianBlur(gray, (41, 41), 0)
    diff = cv2.absdiff(gray, blur)
    _, thresh = cv2.threshold(diff, det_cfg.get("confidence", 0.35) * 255, 255,
                              cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    h, w = frame.shape[:2]
    total_area = h * w
    min_area = total_area * det_cfg.get("min_area_ratio", 0.005)
    labels = []
    for c in contours:
        area = cv2.contourArea(c)
        if area < min_area:
            continue
        x, y, cw, ch = cv2.boundingRect(c)
        labels.append({"label": "object", "box": [int(x), int(y), int(cw), int(ch)],
                       "area_px": int(area)})
    labels.sort(key=lambda l: l["area_px"], reverse=True)
    return labels


def detect_yolo(frame, det_cfg, config):
    """YOLOv8n ONNX detection. Returns labels with class names if model available."""
    import cv2
    import numpy as np
    path = str((__import__("pathlib").Path(__file__).parent.parent / det_cfg["yolo_config"]))
    try:
        net = cv2.dnn.readNetFromONNX(path)
    except Exception as e:
        raise RuntimeError(f"yolo model not available: {e}")
    blob = cv2.dnn.blobFromImage(frame, 1/255.0, (640, 640), swapRB=True)
    net.setInput(blob)
    outs = net.forward()
    labels = []
    h, w = frame.shape[:2]
    if outs.ndim == 3:
        outs = outs[0]
    det_cfg_conf = det_cfg.get("confidence", 0.35)
    for det in outs:
        if len(det) < 6:
            continue
        scores = det[4:]
        cls = int(scores.argmax())
        conf = float(scores[cls])
        if conf < det_cfg_conf:
            continue
        xc, yc, bw, bh = det[0], det[1], det[2], det[3]
        x = int((xc - bw/2) * w); y = int((yc - bh/2) * h)
        cw = int(bw*w); ch = int(bh*h)
        labels.append({"label": f"class_{cls}", "box": [x, y, cw, ch],
                       "conf": conf})
    return labels


def draw_frame(frame, labels, out_jpg=True):
    import cv2
    for l in labels:
        x, y, cw, ch = l["box"]
        cv2.rectangle(frame, (x, y), (x+cw, y+ch), (0, 255, 0), 2)
        cv2.putText(frame, str(l["label"]), (x, max(y-6, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
    if out_jpg:
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            return base64.b64encode(buf.tobytes()).decode("ascii")
    return None


def run_detection(config) -> dict:
    """Capture a frame, run detection, return {ok, labels, b64_image, error}."""
    import cv2
    ok, frame = capture_frame(config)
    if not ok:
        return {"ok": False, "error": frame}
    det_cfg = config["detection"]
    try:
        if det_cfg.get("method", "contour") == "yolo":
            labels = detect_yolo(frame, det_cfg, config)
        else:
            labels = detect_contours(frame, det_cfg)
        b64 = draw_frame(frame, labels)
        return {"ok": True, "labels": labels, "b64_image": b64}
    except Exception as e:
        return {"ok": False, "error": str(e)}
