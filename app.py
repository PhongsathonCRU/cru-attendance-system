import os
from datetime import date
from io import BytesIO
import pandas as pd
from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file
import mysql.connector
from mysql.connector import Error

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'attendance_secret_2026')

# ข้อมูลบัญชีแอดมิน
ADMIN_USERNAME = os.environ.get('ADMIN_USER', 'admin')
ADMIN_PASSWORD = os.environ.get('ADMIN_PASS', '1234')

# ตั้งค่าการเชื่อมต่อ MySQL
db_config = {
    'host': os.environ.get('DB_HOST', 'localhost'),
    'port': int(os.environ.get('DB_PORT', 3306)),
    'user': os.environ.get('DB_USER', 'root'),
    'password': os.environ.get('DB_PASSWORD', ''),
    'database': os.environ.get('DB_NAME', 'attendance_db')
}

def get_db_connection():
    return mysql.connector.connect(**db_config)

# --- 1. ระบบเข้าสู่ระบบแอดมิน ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password'].strip()
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session['admin_logged_in'] = True
            flash('เข้าสู่ระบบแอดมินสำเร็จ', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('admin_logged_in', None)
    flash('ออกจากระบบแล้ว', 'info')
    return redirect(url_for('login'))

# --- 2. แดชบอร์ดแอดมิน (อัปโหลด Excel & จัดการสมาชิก) ---
@app.route('/admin', methods=['GET', 'POST'])
def admin_dashboard():
    if not session.get('admin_logged_in'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # จัดการอัปโหลดไฟล์ Excel
    if request.method == 'POST' and 'excel_file' in request.files:
        file = request.files['excel_file']
        if file.filename == '':
            flash('กรุณาเลือกไฟล์ Excel ก่อนอัปโหลด', 'warning')
        elif file and file.filename.endswith(('.xlsx', '.xls')):
            try:
                df = pd.read_excel(file, dtype={'รหัสนักเรียน': str})
                required_cols = ['รหัสนักเรียน', 'ชื่อ-นามสกุล', 'ระดับชั้น', 'ห้อง']
                
                if not all(col in df.columns for col in required_cols):
                    flash(f'รูปแบบคอลัมน์ไม่ถูกต้อง ต้องมีคอลัมน์: {", ".join(required_cols)}', 'danger')
                else:
                    df = df.dropna(subset=['รหัสนักเรียน', 'ชื่อ-นามสกุล'])
                    added, updated = 0, 0
                    for _, row in df.iterrows():
                        code = str(row['รหัสนักเรียน']).strip()
                        name = str(row['ชื่อ-นามสกุล']).strip()
                        grade = str(row['ระดับชั้น']).strip()
                        room = str(row['ห้อง']).strip()

                        sql = """
                            INSERT INTO students (student_code, full_name, grade_level, classroom)
                            VALUES (%s, %s, %s, %s)
                            ON DUPLICATE KEY UPDATE
                                full_name = VALUES(full_name),
                                grade_level = VALUES(grade_level),
                                classroom = VALUES(classroom)
                        """
                        cursor.execute(sql, (code, name, grade, room))
                        if cursor.rowcount == 1:
                            added += 1
                        elif cursor.rowcount == 2:
                            updated += 1

                    conn.commit()
                    flash(f'นำเข้าข้อมูลสำเร็จ! เพิ่มใหม่ {added} คน, อัปเดตข้อมูลเดิม {updated} คน', 'success')
            except Exception as e:
                flash(f'เกิดข้อผิดพลาดในการอ่านไฟล์ Excel: {e}', 'danger')
        else:
            flash('รองรับเฉพาะไฟล์นามสกุล .xlsx หรือ .xls เท่านั้น', 'danger')

    # ดึงสถิติและรายชื่อสมาชิกทั้งหมด
    cursor.execute("SELECT * FROM students ORDER BY grade_level, classroom, student_code")
    students = cursor.fetchall()

    today_str = date.today().isoformat()
    cursor.execute("""
        SELECT status, COUNT(*) as count 
        FROM attendance_records 
        WHERE attendance_date = %s 
        GROUP BY status
    """, (today_str,))
    stats_raw = cursor.fetchall()
    stats = {'มาเรียน': 0, 'สาย': 0, 'ลา': 0, 'ขาด': 0}
    for s in stats_raw:
        stats[s['status']] = s['count']

    cursor.close()
    conn.close()
    return render_template('admin_dashboard.html', students=students, stats=stats, today=today_str)

# ดาวน์โหลดไฟล์ต้นแบบ Excel
@app.route('/download-template')
def download_template():
    if not session.get('admin_logged_in'):
        return redirect(url_for('login'))

    sample_data = pd.DataFrame({
        'รหัสนักเรียน': ['66001', '66002', '66003'],
        'ชื่อ-นามสกุล': ['นายเรียนดี มีวินัย', 'นางสาวใจใส รักเรียน', 'นายขยัน หมั่นเพียร'],
        'ระดับชั้น': ['ม.4', 'ม.4', 'ม.5'],
        'ห้อง': ['1', '1', '2']
    })
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        sample_data.to_excel(writer, index=False, sheet_name='รายชื่อนักเรียน')
    output.seek(0)
    return send_file(output, download_name='template_students.xlsx', as_attachment=True)

# ลบข้อมูลสมาชิก
@app.route('/delete-student/<int:student_id>', methods=['POST'])
def delete_student(student_id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('login'))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM students WHERE id = %s", (student_id,))
    conn.commit()
    cursor.close()
    conn.close()
    flash('ลบรายชื่อสมาชิกเรียบร้อยแล้ว', 'info')
    return redirect(url_for('admin_dashboard'))

# --- 3. หน้าเช็คเวลาเรียน ---
@app.route('/', methods=['GET', 'POST'])
def attendance():
    selected_date = request.args.get('date', date.today().isoformat())
    selected_grade = request.args.get('grade', '')

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # บันทึกการเช็คชื่อ
    if request.method == 'POST':
        att_date = request.form['attendance_date']
        student_ids = request.form.getlist('student_ids')

        for sid in student_ids:
            status = request.form.get(f'status_{sid}', 'มาเรียน')
            note = request.form.get(f'note_{sid}', '').strip()
            sql = """
                INSERT INTO attendance_records (student_id, attendance_date, status, note)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE status = VALUES(status), note = VALUES(note)
            """
            cursor.execute(sql, (sid, att_date, status, note))

        conn.commit()
        flash(f'บันทึกเวลาเรียนประจำวันที่ {att_date} เรียบร้อยแล้ว', 'success')
        return redirect(url_for('attendance', date=att_date, grade=selected_grade))

    # ดึงตัวเลือกระดับชั้นทั้งหมด
    cursor.execute("SELECT DISTINCT grade_level FROM students ORDER BY grade_level")
    grades = [row['grade_level'] for row in cursor.fetchall()]

    # ดึงรายชื่อนักเรียนพร้อมสถานะการเช็คชื่อของวันที่เลือก
    query = """
        SELECT s.id, s.student_code, s.full_name, s.grade_level, s.classroom,
               a.status, a.note
        FROM students s
        LEFT JOIN attendance_records a 
            ON s.id = a.student_id AND a.attendance_date = %s
    """
    params = [selected_date]
    if selected_grade:
        query += " WHERE s.grade_level = %s"
        params.append(selected_grade)
    query += " ORDER BY s.grade_level, s.classroom, s.student_code"

    cursor.execute(query, tuple(params))
    students = cursor.fetchall()

    cursor.close()
    conn.close()
    return render_template('attendance.html', students=students, selected_date=selected_date, grades=grades, selected_grade=selected_grade)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=True)