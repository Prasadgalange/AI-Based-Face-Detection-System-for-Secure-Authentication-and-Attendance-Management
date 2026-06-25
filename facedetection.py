import os
import cv2
import numpy as np
import threading
import json
from datetime import datetime

# IN-MEMORY DATABASE & CONFIG STATE
USERS = []
ATTENDANCE_LOGS = []
ALERTS = [
    { "title": "System Armed", "msg": "Aegis security core initialized with empty database.", "time": "Just now" }
]

SETTINGS = {
    "confidence": 83,
    "liveness": True,
    "camera_source": "webcam-local"
}

# BIOMETRIC PHOTO EXTRACTION & MATCHING SYSTEM
class FaceIDSystem(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.active = False
        
        # Load OpenCV Deep Learning Face Models from workspace root
        self.detector = cv2.FaceDetectorYN.create("face_detection_yunet_2023mar.onnx", "", (640, 480), score_threshold=0.6)
        self.recognizer = cv2.FaceRecognizerSF.create("face_recognition_sface_2021dec.onnx", "")

    def start(self):
        pass

    def stop(self):
        pass

    def check_liveness(self, face_img):
        # 1. Convert to grayscale for sharpness analysis
        gray = cv2.cvtColor(face_img, cv2.COLOR_BGR2GRAY)
        laplacian_var = cv2.Laplacian(gray, cv2.CV_64F).var()
        
        # 2. Skin Color Tone Check in YCrCb color space
        ycrcb = cv2.cvtColor(face_img, cv2.COLOR_BGR2YCrCb)
        _, cr, cb = cv2.split(ycrcb)
        skin_mask = (cr >= 130) & (cr <= 180) & (cb >= 80) & (cb <= 135)
        skin_pixels_pct = np.sum(skin_mask) / skin_mask.size * 100
        
        # 3. Flat Color Variance Check (Printed Photo Detection)
        cr_std = cr.std()
        cb_std = cb.std()
        
        if laplacian_var < 50:
            raise ValueError(f"Image is too blurry or low quality (Laplacian variance {laplacian_var:.1f} < 50)")
        if skin_pixels_pct < 50.0:
            raise ValueError(f"Liveness check failed: invalid skin tone profile ({skin_pixels_pct:.1f}% skin pixels)")
        if cr_std < 3.0 or cb_std < 3.0:
            raise ValueError(f"Liveness check failed: flat color pattern detected (Cr std: {cr_std:.1f}, Cb std: {cb_std:.1f})")

    def extract_face_feature_from_image(self, img_bytes):
        nparr = np.frombuffer(img_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return None, None
            
        h, w, _ = img.shape
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(img)
        
        if faces is not None and len(faces) > 0:
            face = faces[0]
            aligned_face = self.recognizer.alignCrop(img, face)
            
            # Perform liveness check if enabled
            if SETTINGS.get("liveness", False):
                self.check_liveness(aligned_face)
                
            feature = self.recognizer.feature(aligned_face)
            
            # Encode aligned face image to bytes (JPEG)
            _, buffer = cv2.imencode('.jpg', aligned_face)
            return feature, buffer.tobytes()
            
        return None, None

# Singleton object
face_sys = FaceIDSystem()

# DATABASE HELPER INTERFACES & PERSISTENCE
DB_FILE = 'users_database.json'
LOGBOOK_FILE = 'registration_logbook.txt'

def save_users_to_db():
    serialized_users = []
    for u in USERS:
        u_copy = u.copy()
        if u_copy.get('feature') is not None:
            u_copy['feature'] = u_copy['feature'].tolist()
        serialized_users.append(u_copy)
    try:
        with open(DB_FILE, 'w') as f:
            json.dump(serialized_users, f, indent=4)
    except Exception as e:
        print("Error saving database file:", e)

def load_users_from_db():
    global USERS
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, 'r') as f:
                data = json.load(f)
            USERS.clear()
            for u in data:
                if u.get('feature') is not None:
                    u['feature'] = np.array(u['feature'], dtype=np.float32)
                USERS.append(u)
        except Exception as e:
            print("Error loading database file:", e)

def append_to_logbook(action_type, user_name, user_id, dept, role):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] {action_type}: {user_name} (ID: {user_id}) | Dept: {dept} | Role: {role}\n"
    try:
        with open(LOGBOOK_FILE, 'a') as f:
            f.write(log_line)
    except Exception as e:
        print("Error writing to logbook:", e)

def db_add_user(new_user):
    USERS.append(new_user)
    save_users_to_db()

def db_remove_user(user_id):
    USERS[:] = [u for u in USERS if u['id'] != user_id]
    ATTENDANCE_LOGS[:] = [l for l in ATTENDANCE_LOGS if l['id'] != user_id]
    save_users_to_db()

def db_edit_user(user_id, new_name):
    for user in USERS:
        if user['id'] == user_id:
            user['name'] = new_name
    for log in ATTENDANCE_LOGS:
        if log['id'] == user_id:
            log['name'] = new_name
    save_users_to_db()

# Load users database on startup
load_users_from_db()
