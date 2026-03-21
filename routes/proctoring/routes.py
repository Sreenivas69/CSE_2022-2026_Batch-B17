from flask import Blueprint, request, jsonify
import db
from services import crypto
from services import emailer
import cv2
import numpy as np
import base64
import io
import os
from PIL import Image

bp = Blueprint("proctoring", __name__, url_prefix="/proctor")


@bp.route("/event", methods=["POST"])
def event():
    data = request.get_json(force=True)
    test_id = data.get("test_id")
    event_type = data.get("event_type")
    if not test_id or not event_type:
        return jsonify({"error": "missing"}), 400
    db.execute("INSERT INTO proctor_events (test_id, event_type) VALUES (?, ?)", (test_id, event_type))
    limit_row = db.query_one(
        "SELECT test_configs.tab_switch_limit FROM tests "
        "JOIN test_configs ON test_configs.id = tests.test_config_id WHERE tests.id = ?",
        (test_id,),
    )
    limit = limit_row["tab_switch_limit"] if limit_row else 3
    # Handle different event types
    if event_type == "FACE_VIOLATION":
        # Count face violations
        count_row = db.query_one(
            "SELECT COUNT(*) as c FROM proctor_events WHERE test_id = ? AND event_type = 'FACE_VIOLATION'", (test_id,)
        )
        count = count_row["c"] if count_row else 0
        action = "OK"
        # Show 2 warnings before terminating (terminate on 3rd violation)
        # 1st violation (count=1) → 1st warning
        # 2nd violation (count=2) → 2nd warning
        # 3rd violation (count=3) → TERMINATE
        if count >= 3:  # Terminate after 2 warnings (on 3rd violation)
            action = "TERMINATE"
            db.execute("UPDATE tests SET status = 'TERMINATED' WHERE id = ?", (test_id,))
            # Send termination email
            try:
                emailer.send_termination_email(test_id, "Multiple face detection violations detected")
            except Exception as e:
                print(f"Error sending termination email: {e}")
        elif count >= 1:  # Show warnings for 1st and 2nd violations
            action = "WARN"
        return jsonify({"action": action, "warnings_used": count})
    elif event_type == "TAB_SWITCH":
        count_row = db.query_one(
            "SELECT COUNT(*) as c FROM proctor_events WHERE test_id = ? AND event_type = 'TAB_SWITCH'", (test_id,)
        )
        count = count_row["c"] if count_row else 0
        action = "OK"
        # Terminate on 3rd switch (after 2 warnings)
        # 1st switch (count=1) → 1st warning
        # 2nd switch (count=2) → 2nd warning
        # 3rd switch (count=3) → TERMINATE
        if count >= 3:  # Terminate on 3rd switch
            action = "TERMINATE"
            db.execute("UPDATE tests SET status = 'TERMINATED' WHERE id = ?", (test_id,))
            # Send termination email
            try:
                emailer.send_termination_email(test_id, "Multiple tab switching violations detected")
            except Exception as e:
                print(f"Error sending termination email: {e}")
        elif count >= 2:  # 2nd warning
            action = "WARN"
        elif count >= 1:  # 1st warning
            action = "WARN"
        return jsonify({"action": action, "warnings_used": count})
    else:
        # Other event types
        return jsonify({"action": "OK", "warnings_used": 0})


@bp.route("/video_chunk", methods=["POST"])
def video_chunk():
    test_id = request.form.get("test_id")
    chunk_index = int(request.form.get("chunk_index", "0"))
    # Try both 'file' and 'video_chunk' parameter names for compatibility
    file = request.files.get("file") or request.files.get("video_chunk")
    if not file or not test_id:
        return "missing", 400
    data = file.read()
    iv, encrypted = crypto.encrypt_bytes(data)
    # Use INSERT OR REPLACE to handle duplicate chunk_index (in case of retries)
    db.execute(
        "INSERT OR REPLACE INTO proctor_videos (test_id, chunk_index, encrypted_blob, encryption_iv) VALUES (?, ?, ?, ?)",
        (test_id, chunk_index, encrypted, iv),
    )
    return "ok"


def calculate_eye_aspect_ratio_simple(eye_width, eye_height):
    """Calculate simplified Eye Aspect Ratio (EAR) for fatigue detection using bounding box"""
    # Simplified EAR: ratio of height to width
    # When eyes are open, height is smaller relative to width
    # When eyes are closed, height approaches width
    if eye_width == 0:
        return 0.0
    # Normalize: lower ratio = more open, higher ratio = more closed
    ear = eye_height / eye_width
    # Invert and normalize to standard EAR range (0.0-1.0, where lower = closed)
    # Typical open eye: height/width ≈ 0.2-0.3, closed eye: ≈ 0.5-0.8
    # Convert to standard EAR: lower value = more closed
    normalized_ear = max(0.0, min(1.0, 1.0 - (ear - 0.2) / 0.6))
    return normalized_ear

def detect_fatigue(face_roi, gray_roi, eye_cascade, mouth_cascade):
    """Detect fatigue indicators using OpenCV"""
    fatigue_score = 0.0
    fatigue_factors = {
        "eyes_closed": False,
        "yawning": False,
        "head_down": False,
        "ear_value": 0.0
    }
    
    # Detect eyes
    eyes = eye_cascade.detectMultiScale(gray_roi, scaleFactor=1.1, minNeighbors=5, minSize=(20, 20))
    
    if len(eyes) >= 2:
        # Calculate average EAR for both eyes using simplified method
        ear_values = []
        for (ex, ey, ew, eh) in eyes:
            # Use simplified EAR calculation based on eye bounding box dimensions
            ear = calculate_eye_aspect_ratio_simple(ew, eh)
            ear_values.append(ear)
        
        if ear_values:
            avg_ear = np.mean(ear_values)
            fatigue_factors["ear_value"] = float(avg_ear)
            # EAR threshold: below 0.3 indicates closed eyes (fatigue)
            # Lower EAR value = more closed eyes
            if avg_ear < 0.2:
                fatigue_factors["eyes_closed"] = True
                fatigue_score += 40.0  # High fatigue - eyes very closed
            elif avg_ear < 0.3:
                fatigue_factors["eyes_closed"] = True
                fatigue_score += 30.0  # Moderate fatigue - eyes partially closed
            elif avg_ear < 0.4:
                fatigue_score += 15.0  # Low fatigue - eyes slightly droopy
    elif len(eyes) == 1:
        # Only one eye detected - might be looking away or partially visible
        (ex, ey, ew, eh) = eyes[0]
        ear = calculate_eye_aspect_ratio_simple(ew, eh)
        fatigue_factors["ear_value"] = float(ear)
        fatigue_score += 20.0
    else:
        # Eyes not detected - might be closed or looking away
        fatigue_score += 30.0
        fatigue_factors["eyes_closed"] = True
        fatigue_factors["ear_value"] = 0.0
    
    # Detect mouth for yawning (if cascade is available)
    if mouth_cascade is not None and not mouth_cascade.empty():
        mouths = mouth_cascade.detectMultiScale(gray_roi, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))
        if len(mouths) > 0:
            for (mx, my, mw, mh) in mouths:
                # Check if mouth is open (height/width ratio)
                mouth_ratio = mh / mw if mw > 0 else 0
                if mouth_ratio > 0.5:  # Open mouth indicates yawning
                    fatigue_factors["yawning"] = True
                    fatigue_score += 30.0
                    break
    
    # Check head position (if face is too low in frame, might be looking down)
    face_center_y = face_roi[1] + face_roi[3] // 2
    # This is a simplified check - in real implementation, use head pose estimation
    # For now, we'll use face position relative to image
    
    # Normalize fatigue score to 0-100
    fatigue_score = min(100.0, max(0.0, fatigue_score))
    
    return fatigue_score, fatigue_factors


@bp.route("/detect_face", methods=["POST"])
def detect_face():
    """
    Detect faces in an image frame using OpenCV Python.
    Also calculates fatigue score, movement, and face count.
    Accepts base64-encoded image data and returns face count, positions, fatigue score, and movement.
    """
    try:
        data = request.get_json(force=True)
        test_id = data.get("test_id")
        image_data = data.get("image")  # Base64 encoded image
        
        if not image_data:
            print(f"[FACE DETECTION] Missing image data. test_id: {test_id}")
            return jsonify({"error": "missing image"}), 400
        
        # Remove data URL prefix if present
        if "," in image_data:
            image_data = image_data.split(",")[1]
        
        # Decode base64 image
        try:
            image_bytes = base64.b64decode(image_data)
            image = Image.open(io.BytesIO(image_bytes))
        except Exception as e:
            print(f"[FACE DETECTION] Error decoding image: {e}")
            return jsonify({"error": f"Invalid image data: {str(e)}"}), 400
        
        # Convert PIL Image to OpenCV format (numpy array)
        opencv_image = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(opencv_image, cv2.COLOR_BGR2GRAY)
        
        # Load cascades (cache them to avoid reloading every time)
        if not hasattr(detect_face, 'face_cascade') or detect_face.face_cascade is None:
            cascade_path = cv2.data.haarcascades
            detect_face.face_cascade = cv2.CascadeClassifier(cascade_path + 'haarcascade_frontalface_default.xml')
            detect_face.eye_cascade = cv2.CascadeClassifier(cascade_path + 'haarcascade_eye.xml')
            
            # Try to load mouth cascade (may not be available in all OpenCV installations)
            detect_face.mouth_cascade = None
            try:
                # Try common cascade file names in order of preference
                cascade_files = [
                    'haarcascade_mcs_mouth.xml',
                    'haarcascade_mouth.xml',
                    'haarcascade_smile.xml'
                ]
                
                for cascade_file in cascade_files:
                    try:
                        cascade_path_full = cascade_path + cascade_file
                        if os.path.exists(cascade_path_full):
                            test_cascade = cv2.CascadeClassifier(cascade_path_full)
                            if not test_cascade.empty():
                                detect_face.mouth_cascade = test_cascade
                                print(f"[FACE DETECTION] Loaded mouth cascade: {cascade_file}")
                                break
                    except Exception:
                        continue
                
                # If still not found, try alternative system paths
                if detect_face.mouth_cascade is None or detect_face.mouth_cascade.empty():
                    alt_mouth_paths = [
                        '/usr/share/opencv4/haarcascades/haarcascade_mcs_mouth.xml',
                        '/usr/local/share/opencv4/haarcascades/haarcascade_mcs_mouth.xml',
                        '/usr/share/opencv/haarcascades/haarcascade_mcs_mouth.xml',
                    ]
                    for alt_path in alt_mouth_paths:
                        try:
                            if os.path.exists(alt_path):
                                test_cascade = cv2.CascadeClassifier(alt_path)
                                if not test_cascade.empty():
                                    detect_face.mouth_cascade = test_cascade
                                    print(f"[FACE DETECTION] Loaded mouth cascade from: {alt_path}")
                                    break
                        except Exception:
                            continue
                
                if detect_face.mouth_cascade is None or (hasattr(detect_face.mouth_cascade, 'empty') and detect_face.mouth_cascade.empty()):
                    detect_face.mouth_cascade = None
                    print(f"[FACE DETECTION] Mouth cascade not available, yawning detection disabled (this is OK)")
            except Exception as e:
                detect_face.mouth_cascade = None
                print(f"[FACE DETECTION] Could not load mouth cascade: {e} (this is OK, yawning detection disabled)")
            
            if detect_face.face_cascade.empty():
                print(f"[FACE DETECTION] Failed to load face cascade")
                return jsonify({"error": "face cascade not loaded"}), 500
        
        # Detect faces
        faces = detect_face.face_cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(50, 50),
            flags=cv2.CASCADE_SCALE_IMAGE
        )
        
        # Convert faces to list of dictionaries and calculate fatigue
        faces_list = []
        total_fatigue_score = 0.0
        fatigue_details = []
        
        for (x, y, w, h) in faces:
            face_dict = {
                "x": int(x),
                "y": int(y),
                "width": int(w),
                "height": int(h),
                "center_x": int(x + w / 2),
                "center_y": int(y + h / 2)
            }
            faces_list.append(face_dict)
            
            # Calculate fatigue for this face
            face_roi_gray = gray[y:y+h, x:x+w]
            face_roi_color = opencv_image[y:y+h, x:x+w]
            
            fatigue_score, fatigue_factors = detect_fatigue(
                (x, y, w, h),
                face_roi_gray,
                detect_face.eye_cascade,
                detect_face.mouth_cascade
            )
            
            total_fatigue_score += fatigue_score
            fatigue_details.append({
                "fatigue_score": round(fatigue_score, 2),
                "factors": fatigue_factors
            })
        
        # Calculate average fatigue score
        avg_fatigue_score = total_fatigue_score / len(faces_list) if len(faces_list) > 0 else 0.0
        
        # Calculate movement (simplified - based on face position changes)
        # This would be better tracked across frames, but for now we'll return face positions
        movement_detected = len(faces_list) > 1  # Multiple faces = movement/change
        
        result = {
            "face_count": len(faces_list),
            "faces": faces_list,
            "image_width": int(opencv_image.shape[1]),
            "image_height": int(opencv_image.shape[0]),
            "fatigue_score": round(avg_fatigue_score, 2),
            "fatigue_details": fatigue_details,
            "movement_detected": movement_detected
        }
        
        # Print to console as requested
        print(f"\n{'='*60}")
        print(f"[FACE DETECTION] Test ID: {test_id}")
        print(f"[FACE DETECTION] Number of Faces: {result['face_count']}")
        print(f"[FACE DETECTION] Fatigue Score: {result['fatigue_score']}/100")
        print(f"[FACE DETECTION] Movement Detected: {result['movement_detected']}")
        if result['face_count'] > 0:
            print(f"[FACE DETECTION] Face Positions:")
            for idx, face in enumerate(result['faces']):
                print(f"  Face {idx+1}: Center=({face['center_x']}, {face['center_y']}), Size={face['width']}x{face['height']}")
                if idx < len(fatigue_details):
                    fd = fatigue_details[idx]
                    print(f"    Fatigue: {fd['fatigue_score']}/100")
                    print(f"    Factors: Eyes Closed={fd['factors']['eyes_closed']}, Yawning={fd['factors']['yawning']}, EAR={fd['factors']['ear_value']:.3f}")
        print(f"{'='*60}\n")
        
        return jsonify(result)
        
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"[FACE DETECTION] Error: {e}\n{error_trace}")
        return jsonify({"error": str(e)}), 500




