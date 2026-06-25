import os
import random
import base64
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, make_response, Response

# Import modular biometrics components
from facedetection import (
    face_sys, USERS, ATTENDANCE_LOGS, ALERTS, SETTINGS,
    db_add_user, db_remove_user, db_edit_user, append_to_logbook
)

app = Flask(__name__)
app.secret_key = "aegis_secure_face_detection_key"

# CONTEXT PROCESSORS FOR HEADER METRICS
@app.context_processor
def inject_global_data():
    return {
        "alert_count": len(ALERTS),
        "alerts": ALERTS,
        "settings": SETTINGS
    }

# PORTAL ROUTING & CONTROLLERS
# 1. Entrance / Gateway (Directly opens Face Scan)
@app.route('/')
def index():
  if 'user_id' in session:
    if session.get('user_role') == 'Admin Access':
      return redirect(url_for('dashboard'))
    else:
      return redirect(url_for('user_home'))
  return render_template('login_scan.html')

@app.route('/login_credentials')
def login_credentials():
  if 'user_id' in session:
    if session.get('user_role') == 'Admin Access':
      return redirect(url_for('dashboard'))
    else:
      return redirect(url_for('user_home'))
  return render_template('login.html', error=None)

@app.route('/login', methods=['POST'])
def login():
    username = request.form.get('username')
    password = request.form.get('password')
    
    # Check default master admin override
    if username == 'admin' and password == 'admin@123':
        session['user_id'] = "U000"
        session['user_name'] = "Administrator"
        session['user_role'] = "Admin Access"
        session['user_avatar'] = "https://images.unsplash.com/photo-1534528741775-53994a69daeb?q=80&w=256&auto=format&fit=crop"
        
        new_alert = {
            "title": "Credential Authentication",
            "msg": "Administrator portal login verified.",
            "time": "Just now"
        }
        ALERTS.insert(0, new_alert)
        return redirect(url_for('dashboard'))
        
    return render_template('login.html', error="Authentication Error: Invalid admin credentials.")

# Biometric login scan page
@app.route('/login_scan')
def login_scan():
    return render_template('login_scan.html')

# Biometric verification redirect (now via photo upload POST)
@app.route('/login_verify', methods=['POST'])
def login_verify():
    photo_data = request.form.get('photo_data')
    photo_file = request.files.get('photo')
    
    if photo_data:
        if ',' in photo_data:
            photo_data = photo_data.split(',')[1]
        photo_bytes = base64.b64decode(photo_data)
    elif photo_file and photo_file.filename != '':
        photo_bytes = photo_file.read()
    else:
        return render_template('login.html', error="Biometric Verification Failed: No photo captured or uploaded.")
        
    try:
        feature, _ = face_sys.extract_face_feature_from_image(photo_bytes)
    except ValueError as e:
        return render_template('login.html', error=f"Biometric Verification Failed: {str(e)}")
    
    if feature is None:
        return render_template('login.html', error="Biometric Verification Failed: No face detected in photo.")

    # Match features against enrolled templates
    best_match_user = None
    best_similarity = 0.0

    for user in USERS:
        if user.get('feature') is not None and user.get('role') != 'Admin Access':
            # Run matching on SFace models
            import cv2
            similarity = face_sys.recognizer.match(user['feature'], feature, cv2.FaceRecognizerSF_FR_COSINE)
            if similarity > best_similarity:
                best_similarity = similarity
                best_match_user = user

    thresh = float(SETTINGS['confidence']) / 100.0
    
    if best_match_user and best_similarity >= thresh:
        # Bind session data
        session['user_id'] = best_match_user['id']
        session['user_name'] = best_match_user['name']
        session['user_role'] = best_match_user['role']
        session['user_avatar'] = best_match_user['avatar']
        session['user_email'] = best_match_user['email']
        session['user_dept'] = best_match_user['dept']

        # Record biometric presence log
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
        
        existing = next((l for l in ATTENDANCE_LOGS if l['id'] == best_match_user['id']), None)
        if existing:
            existing['status'] = 'PRESENT'
            existing['time'] = timestamp
            existing['mode'] = 'Face Biometrics'
            existing['confidence'] = f"{best_similarity*100:.1f}%"
        else:
            ATTENDANCE_LOGS.insert(0, {
                "name": best_match_user['name'],
                "id": best_match_user['id'],
                "time": timestamp,
                "mode": "Face Biometrics",
                "status": "PRESENT",
                "confidence": f"{best_similarity*100:.1f}%",
                "avatar": best_match_user['avatar']
            })
            
        new_alert = {
            "title": "Face ID Authenticated",
            "msg": f"Matched {best_match_user['name']} with {best_similarity*100:.1f}% confidence.",
            "time": "Just now"
        }
        ALERTS.insert(0, new_alert)
        return redirect(url_for('user_home'))

    # Auth failed
    return render_template('login.html', error="Biometric Scan Failed: Unauthorized subject or low matching confidence.")

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

# 2. Main Dashboard Landing (Admin)
@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session or session.get('user_role') != 'Admin Access':
        return redirect(url_for('index'))
        
    registered_count = len(USERS)
    present_count = len([l for l in ATTENDANCE_LOGS if l['status'] == 'PRESENT'])
    absent_count = len(USERS) - present_count
    if absent_count < 0:
        absent_count = 0
        
    stats = {
        "registered": registered_count,
        "present": present_count,
        "absent": absent_count
    }

    return render_template('dashboard.html', stats=stats, users=USERS, logs=ATTENDANCE_LOGS)

# 3. Dedicated User Homepage
@app.route('/user_home')
def user_home():
    if 'user_id' not in session:
        return redirect(url_for('index'))
    
    # Retrieve this user's check-in log entry
    log_entry = next((l for l in ATTENDANCE_LOGS if l['id'] == session.get('user_id')), None)
    return render_template('user_home.html', log_entry=log_entry)

# 4. Face Registration
@app.route('/registration')
def registration():
    if 'user_id' not in session or session.get('user_role') != 'Admin Access':
        return redirect(url_for('index'))
    return render_template('registration.html')

@app.route('/registration/save', methods=['POST'])
def save_registration():
    if 'user_id' not in session or session.get('user_role') != 'Admin Access':
        return redirect(url_for('index'))
        
    name = request.form.get('name')
    email = request.form.get('email')
    dept = request.form.get('dept')
    role = request.form.get('role')
    
    u_id = f"U{random.randint(100, 999)}"
    
    photo_data = request.form.get('photo_data')
    photo_file = request.files.get('photo')
    
    if photo_data:
        if ',' in photo_data:
            photo_data = photo_data.split(',')[1]
        photo_bytes = base64.b64decode(photo_data)
    elif photo_file and photo_file.filename != '':
        photo_bytes = photo_file.read()
    else:
        return render_template('registration.html', error="Enrollment Failed: No photo captured or uploaded.")
        
    try:
        face_feature, aligned_face_bytes = face_sys.extract_face_feature_from_image(photo_bytes)
    except ValueError as e:
        new_alert = {
            "title": "Biometric Failure",
            "msg": f"Failed to register user {name}: {str(e)}",
            "time": "Just now"
        }
        ALERTS.insert(0, new_alert)
        return render_template('registration.html', error=f"Enrollment Failed: {str(e)}")
        
    if face_feature is None:
        new_alert = {
            "title": "Biometric Failure",
            "msg": f"Failed to register user {name} because no face was detected in the photo.",
            "time": "Just now"
        }
        ALERTS.insert(0, new_alert)
        return render_template('registration.html', error="Enrollment Failed: No face detected in uploaded photo. Please try a different photo.")

    # Save aligned face crop as avatar
    os.makedirs(os.path.join(app.root_path, 'static', 'uploads'), exist_ok=True)
    filename = f"{u_id}.jpg"
    filepath = os.path.join(app.root_path, 'static', 'uploads', filename)
    with open(filepath, 'wb') as f:
        f.write(aligned_face_bytes)
        
    avatar = url_for('static', filename=f"uploads/{filename}")

    new_user = {
        "id": u_id,
        "name": name,
        "email": email,
        "dept": dept,
        "role": role,
        "status": "Active",
        "avatar": avatar,
        "feature": face_feature
    }
    
    db_add_user(new_user)
    append_to_logbook("REGISTERED", name, u_id, dept, role)
    
    # Pre-populate absent log
    ATTENDANCE_LOGS.append({
        "name": name,
        "id": u_id,
        "time": "---",
        "mode": "None",
        "status": "ABSENT",
        "confidence": "---",
        "avatar": avatar
    })

    new_alert = {
        "title": "Registration Database",
        "msg": f"Successfully registered face credentials for {name} ({role}).",
        "time": "Just now"
    }
    ALERTS.insert(0, new_alert)

    return redirect(url_for('dashboard'))

# 5. Remove User Profile
@app.route('/users/delete/<user_id>')
def delete_user(user_id):
    if 'user_id' not in session or session.get('user_role') != 'Admin Access':
        return redirect(url_for('index'))
        
    user = next((u for u in USERS if u['id'] == user_id), None)
    if user:
        db_remove_user(user_id)
        append_to_logbook("DELETED", user['name'], user['id'], user['dept'], user['role'])
        
        new_alert = {
            "title": "Access Control Updates",
            "msg": f"Purged facial templates for {user['name']} ({user_id}) from database.",
            "time": "Just now"
        }
        ALERTS.insert(0, new_alert)

    return redirect(url_for('dashboard'))

# BOOTSTRAP TRIGGER
if __name__ == '__main__':
    # Ensure static uploads directory exists
    os.makedirs(os.path.join(app.root_path, 'static', 'uploads'), exist_ok=True)
    # Flask serves templates on port 8082
    app.run(host='0.0.0.0', port=8082, debug=True)