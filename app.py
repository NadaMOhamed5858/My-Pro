import os
import sqlite3
import random
import string
import json
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from datetime import datetime
from groq import Groq
from dotenv import load_dotenv

load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'malak_smart_study_2026')
client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# --- إعداد قاعدة البيانات ---
def init_db():
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    # إنشاء الجدول مع عمود student_plan لتخزين الجدول النهائي لكل كود
    c.execute('''CREATE TABLE IF NOT EXISTS codes 
                 (code TEXT PRIMARY KEY, 
                  is_used INTEGER DEFAULT 0, 
                  student_plan TEXT)''')
    
    c.execute('SELECT COUNT(*) FROM codes')
    if c.fetchone()[0] == 0:
        print("جاري توليد 10,000 كود... يرجى الانتظار.")
        all_codes = set()
        chars = string.ascii_uppercase + string.digits
        while len(all_codes) < 10000:
            all_codes.add(''.join(random.choice(chars) for _ in range(4)))
        c.executemany('INSERT INTO codes (code, is_used) VALUES (?, 0, NULL)', [(code,) for code in all_codes])
        with open('my_student_codes.txt', 'w') as f:
            for code in sorted(list(all_codes)): f.write(f"{code}\n")
    conn.commit()
    conn.close()

init_db()

# --- المسارات ---

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        user_code = request.form.get('access_code', '').strip().upper()
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute('SELECT is_used, student_plan FROM codes WHERE code = ?', (user_code,))
        res = c.fetchone()
        
        if res:
            is_used, student_plan = res
            session['auth'] = True
            session['user_code'] = user_code
            
            # لو الطالب مسجل وعنده جدول محفوظ، يدخل على الداشبورد فوراً
            if student_plan:
                session['plan'] = student_plan
                conn.close()
                return redirect(url_for('dashboard'))
            
            # لو كود لسه جديد، يكمل التسجيل
            conn.close()
            return redirect(url_for('register'))
        
        conn.close()
        return render_template('index.html', error="الكود غير صحيح!")
    return render_template('index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if not session.get('auth'): return redirect(url_for('index'))
    if request.method == 'POST':
        session['user_data'] = request.form.to_dict()
        return redirect(url_for('schedule_info'))
    return render_template('register.html')

@app.route('/schedule_info', methods=['GET', 'POST'])
def schedule_info():
    if not session.get('auth'): return redirect(url_for('index'))
    if request.method == 'POST':
        session['routine'] = request.form.to_dict()
        return redirect(url_for('exam'))
    return render_template('schedule_info.html')

@app.route('/exam')
def exam():
    if not session.get('auth'): return redirect(url_for('index'))
    user = session.get('user_data', {})
    prompt = f"ولد 10 أسئلة MCQ متنوعة لمستوى {user.get('grade')} {user.get('stage')} منهج مصر. الرد JSON فقط يحتوي على 'questions' وبداخلها 'q', 'a', 'correct', 'subject'."
    try:
        completion = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"}
        )
        session['questions'] = json.loads(completion.choices[0].message.content).get('questions', [])
    except: session['questions'] = []
    return render_template('exam.html', questions=session['questions'])

@app.route('/analyze_results', methods=['POST'])
def analyze_results():
    if not session.get('auth'): return redirect(url_for('index'))
    answers = request.form.to_dict()
    questions = session.get('questions', [])
    score = 0
    weakness = []
    for i, q in enumerate(questions):
        if answers.get(f'q{i}') == q['correct']: score += 1
        else: weakness.append(q['subject'])
    
    user = session.get('user_data', {})
    routine = session.get('routine', {})
    days = {"Saturday":"السبت","Sunday":"الأحد","Monday":"الاثنين","Tuesday":"الثلاثاء","Wednesday":"الأربعاء","Thursday":"الخميس","Friday":"الجمعة"}
    today = days.get(datetime.now().strftime("%A"), "اليوم")
    today_routine = routine.get(f'routine_{today}', 'لا يوجد التزامات مسجلة')

    # الـ Prompt المعدل عشان يطلع جدول دقيق بناءً على روتين الطالب الحقيقي
    prompt = f"""
    أنت خبير تنظيم وقت محترف. الطالب: {user.get('name')} في {user.get('grade')}.
    بيانات الطالب الحقيقية:
    - المواد الضعيفة (ركز عليها): {set(weakness)}.
    - روتين يومه ومواعيده الثابتة: "{today_routine}".

    المطلوب: صمم جدول يومي مخصص جداً لهذا الطالب بصيغة HTML Bootstrap table.
    قواعد العمل:
    1. ابدأ الجدول من ساعة الاستيقاظ حتى النوم.
    2. التزم حرفياً بالمواعيد التي ذكرها الطالب في الروتين (مثل مدرسة أو دروس) وضعها في الجدول كما هي.
    3. املأ الفراغات الباقية بـ (مذاكرة المواد الضعيفة، صلاة، غداء، راحة).
    4. اجعل التوقيت بنظام (من الساعة كذا : إلى الساعة كذا).
    5. الرد HTML فقط (الجدول وتنسيق جذاب) بدون أي مقدمات أو كلام خارج الجدول.
    """
    
    try:
        completion = client.chat.completions.create(model="llama-3.3-70b-versatile", messages=[{"role": "user", "content": prompt}])
        final_plan = completion.choices[0].message.content.replace('```html', '').replace('```', '')
        
        # حفظ الخطة في قاعدة البيانات وربطها بالكود عشان لما يدخل تاني يلاقيها
        user_code = session.get('user_code')
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute('UPDATE codes SET is_used = 1, student_plan = ? WHERE code = ?', (final_plan, user_code))
        conn.commit()
        conn.close()
        
        session['plan'] = final_plan
        return redirect(url_for('dashboard'))
    except: return "حدث خطأ في تحليل البيانات"

@app.route('/dashboard')
def dashboard():
    if not session.get('auth'): return redirect(url_for('index'))
    return render_template('dashboard.html', plan=session.get('plan', ''))

@app.route('/ask-bot', methods=['POST'])
def ask_bot():
    msg = request.json.get('message', '')
    completion = client.chat.completions.create(model="llama-3.3-70b-versatile", messages=[{"role": "user", "content": msg}])
    return jsonify({'reply': completion.choices[0].message.content})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)
