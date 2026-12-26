import hashlib
import os
import re
import secrets
from functools import wraps
from pathlib import Path

import certifi
import mysql.connector
import requests
from authlib.integrations.flask_client import OAuth, OAuthError
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

ON_RENDER = bool(os.getenv('RENDER'))

app = Flask(__name__)
# Set SECRET_KEY on the host. Locally a random one is used, so a restart logs you out.
app.secret_key = os.getenv('SECRET_KEY') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SECURE=ON_RENDER)

if ON_RENDER:
    # Render handles https in front of the app. This makes the links we send to Google use https.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# Google login switches on when both values are set on the host.
GOOGLE_ON = bool(os.getenv('GOOGLE_CLIENT_ID') and os.getenv('GOOGLE_CLIENT_SECRET'))
google = OAuth(app).register(
    'google',
    client_id=os.getenv('GOOGLE_CLIENT_ID'),
    client_secret=os.getenv('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile', 'timeout': 15},
)

EMAIL_DOMAIN = '@snu.edu.in'  # only these addresses can register

MAJORS = ['Computer Science', 'Electrical Engineering', 'Mechanical Engineering',
          'Mathematics', 'Physics', 'Information Technology']

# ── Database ─────────────────────────────────────────────────────

_tables_ready = False


def connect():
    global _tables_ready
    options = dict(
        host=os.getenv('DB_HOST', 'localhost'),
        port=int(os.getenv('DB_PORT', '3306')),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD', ''),
        charset='utf8mb4', collation='utf8mb4_general_ci',
        connection_timeout=15,
    )
    if os.getenv('DB_SSL', '').lower() == 'true':
        options.update(ssl_ca=certifi.where(), ssl_verify_cert=True, ssl_verify_identity=True)
    name = os.getenv('DB_NAME', 'skillsync')
    if not re.fullmatch(r'\w+', name):
        raise RuntimeError('DB_NAME may only contain letters, digits and _')
    db = mysql.connector.connect(**options)
    cur = db.cursor()
    if not _tables_ready:
        cur.execute(f'CREATE DATABASE IF NOT EXISTS `{name}`')
    cur.execute(f'USE `{name}`')
    if not _tables_ready:
        sql = (Path(__file__).parent / 'schema.sql').read_text()
        sql = '\n'.join(l for l in sql.splitlines() if not l.startswith('--'))
        for statement in filter(str.strip, sql.split(';')):
            cur.execute(statement)
        # Databases made by an earlier version stored roll numbers as INT, too small for 10 digits.
        cur.execute("""SELECT data_type FROM information_schema.columns
                       WHERE table_schema=%s AND table_name='students' AND column_name='rollno'""", (name,))
        kind = cur.fetchone()[0]
        if (kind.decode() if isinstance(kind, (bytes, bytearray)) else kind).lower() == 'int':
            cur.execute('ALTER TABLE students MODIFY rollno BIGINT')
        cur.execute("""SELECT COUNT(*) FROM information_schema.columns
                       WHERE table_schema=%s AND table_name='students' AND column_name='email_verified'""", (name,))
        if not cur.fetchone()[0]:
            cur.execute('ALTER TABLE students ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT FALSE')
        db.commit()
        _tables_ready = True
    cur.close()
    return db


def db():
    if 'db' not in g:
        g.db = connect()
    return g.db


def rows(sql, params=()):
    cur = db().cursor(dictionary=True)
    cur.execute(sql, params)
    result = cur.fetchall()
    cur.close()
    return result


def row(sql, params=()):
    result = rows(sql, params)
    return result[0] if result else None


def run(sql, params=()):
    """Run a write and return how many rows it changed. Call db().commit() after."""
    cur = db().cursor()
    cur.execute(sql, params)
    count = cur.rowcount
    cur.close()
    return count


@app.teardown_appcontext
def close_db(_error):
    conn = g.pop('db', None)
    if conn is not None:
        conn.close()


@app.errorhandler(mysql.connector.Error)
def database_error(error):
    app.logger.error('Database error: %s', error)
    return render_template('error.html', title="SkillSync can't reach its database",
                           text='Please try again in a minute.'), 503


@app.errorhandler(400)
def bad_request(_error):
    return render_template('error.html', title='This page is out of date',
                           text='Go back, refresh the page and try again.'), 400


@app.errorhandler(404)
def not_found(_error):
    return render_template('error.html', title='Page not found',
                           text='The link may be old or mistyped.'), 404


# ── Sessions and form protection ─────────────────────────────────

def session_key(student):
    return hashlib.sha256(student['password_hash'].encode()).hexdigest()[:16]


def start_session(student):
    session.clear()
    session.update(user_id=student['snuid'], name=student['name'], key=session_key(student))


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in first.', 'error')
            return redirect(url_for('login'))
        # A changed password or a deleted account logs out every old session.
        student = row('SELECT password_hash FROM students WHERE snuid=%s', (session['user_id'],))
        if not student or session.get('key') != session_key(student):
            session.clear()
            flash('Please log in again.', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper


@app.before_request
def check_form_token():
    if request.method == 'POST':
        sent = request.form.get('csrf', '')
        if not secrets.compare_digest(sent.encode(), session.get('csrf', '').encode()) or not sent:
            abort(400)


@app.context_processor
def shared():
    def csrf():
        return session.setdefault('csrf', secrets.token_hex(16))
    waiting = g.get('waiting', 0)
    return dict(csrf=csrf, waiting=waiting, google_on=GOOGLE_ON)


def count_waiting():
    g.waiting = row("SELECT COUNT(*) AS n FROM matchrequests WHERE receiver_id=%s AND status='pending'",
                    (session['user_id'],))['n']


def password_ok(password):
    return (len(password) >= 8 and re.search('[A-Z]', password) and re.search('[a-z]', password)
            and re.search('[0-9]', password) and re.search(r'[^A-Za-z0-9\s]', password))


# ── Register, log in, log out ────────────────────────────────────

@app.route('/')
def index():
    return redirect(url_for('dashboard' if 'user_id' in session else 'login'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.args.get('with') == 'password':
        session.pop('google', None)
    # Set after Google has confirmed the address. The email then comes from here, never from the form.
    verified = session.get('google')
    form = {k: v.strip() for k, v in request.form.items() if k != 'password'}
    if verified and request.method == 'GET':
        form['name'] = verified['name']
    if request.method == 'POST':
        password = request.form.get('password', '')
        snuid = form.get('snuid', '').upper()
        email = verified['email'] if verified else form.get('email', '').lower()
        problem = None
        if not re.fullmatch(r'[A-Z]{2}[0-9]{3}', snuid):
            problem = 'Student ID must be 2 letters and 3 numbers, like AB123.'
        elif not form.get('name') or len(form['name']) > 50:
            problem = 'Enter your name, up to 50 characters.'
        elif not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email) or len(email) > 100:
            problem = 'Enter a valid email address.'
        elif not email.endswith(EMAIL_DOMAIN):
            problem = f'Use your university email, ending in {EMAIL_DOMAIN}.'
        elif not re.fullmatch(r'[0-9]{10}', form.get('rollno', '')):
            problem = 'Roll number must be exactly 10 digits.'
        elif not re.fullmatch(r'[0-9]{10}', form.get('contact', '')):
            problem = 'Phone number must be exactly 10 digits, without +91.'
        elif not verified and not password_ok(password):
            problem = 'Password needs 8 or more characters, with upper and lower case, a number and a symbol.'
        elif (form.get('year') not in ('1', '2', '3', '4') or form.get('gender') not in ('M', 'F', 'O')
              or form.get('major') not in MAJORS):
            problem = 'Choose your year, gender and major from the lists.'
        elif row('SELECT 1 AS x FROM students WHERE rollno=%s', (int(form['rollno']),)):
            problem = 'That roll number is already registered.'
        elif row('SELECT 1 AS x FROM students WHERE contact=%s', (form['contact'],)):
            problem = 'That phone number is already registered.'
        else:
            try:
                run("""INSERT INTO students (snuid, name, rollno, emailid, password_hash, email_verified, year, gender, major, contact)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (snuid, form['name'], int(form['rollno']), email,
                     no_password() if verified else generate_password_hash(password), bool(verified),
                     int(form['year']), form['gender'], form['major'], form['contact']))
                db().commit()
                if verified:
                    start_session(row('SELECT * FROM students WHERE snuid=%s', (snuid,)))
                    return redirect(url_for('dashboard'))
                flash('Account created. You can log in now.', 'success')
                return redirect(url_for('login'))
            except mysql.connector.IntegrityError:
                problem = 'Those details are already registered. Try logging in.'
        flash(problem, 'error')
    return render_template('register.html', form=form, majors=MAJORS, domain=EMAIL_DOMAIN, verified=verified)


@app.route('/login', methods=['GET', 'POST'])
def login():
    email = request.form.get('email', '').strip().lower()
    if request.method == 'POST':
        student = row('SELECT * FROM students WHERE emailid=%s', (email,))
        if student and check_password_hash(student['password_hash'], request.form.get('password', '')):
            start_session(student)
            return redirect(url_for('dashboard'))
        flash('Wrong email or password.', 'error')
    return render_template('login.html', email=email)


def no_password():
    """A stored value that no typed password can match. Used for Google-only accounts."""
    return 'google:' + secrets.token_hex(16)


@app.route('/auth/google')
def google_login():
    if not GOOGLE_ON:
        abort(404)
    return google.authorize_redirect(url_for('google_callback', _external=True), prompt='select_account',
                                     hd=EMAIL_DOMAIN.lstrip('@'))


@app.route('/auth/google/callback')
def google_callback():
    if not GOOGLE_ON:
        abort(404)
    try:
        info = google.authorize_access_token().get('userinfo') or {}
    except (OAuthError, requests.RequestException) as error:
        app.logger.warning('Google login failed: %s', error)
        flash('Google login did not finish. Please try again.', 'error')
        return redirect(url_for('login'))
    email = (info.get('email') or '').lower()
    # hd is Google's own statement that this account belongs to the university.
    if not (info.get('email_verified') and email.endswith(EMAIL_DOMAIN) and info.get('hd') == EMAIL_DOMAIN.lstrip('@')):
        flash(f'Use your university Google account, ending in {EMAIL_DOMAIN}.', 'error')
        return redirect(url_for('login'))
    student = row('SELECT * FROM students WHERE emailid=%s', (email,))
    if not student:
        session.clear()
        session['google'] = {'email': email, 'name': (info.get('name') or '')[:50]}
        return redirect(url_for('register'))
    if not student['email_verified']:
        # Whoever set this password never proved they own the address, so it stops working now.
        run('UPDATE students SET email_verified=1, password_hash=%s WHERE snuid=%s', (no_password(), student['snuid']))
        db().commit()
        student = row('SELECT * FROM students WHERE snuid=%s', (student['snuid'],))
        start_session(student)
        flash('Google login is on for your account. Your old password no longer works.', 'success')
    else:
        start_session(student)
    return redirect(url_for('dashboard'))


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('You are logged out.', 'success')
    return redirect(url_for('login'))


# ── Finding people ───────────────────────────────────────────────

def add_courses(people, key='snuid'):
    """Attach the courses each person can teach."""
    for p in people:
        p['courses'] = []
    if people:
        ids = [p[key] for p in people]
        marks = ','.join(['%s'] * len(ids))
        found = rows(f"""SELECT cs.student_id, c.course, c.course_name FROM course_strengths cs
                         JOIN courses c ON c.course = cs.course
                         WHERE cs.student_id IN ({marks}) ORDER BY c.course""", ids)
        for p in people:
            p['courses'] = [c for c in found if c['student_id'] == p[key]]
    return people


def find_people(search='', sort='major', limit=50):
    """Students you are not matched with and have no open request with."""
    me = session['user_id']
    sql = """
        SELECT s.snuid, s.name, s.year, s.major FROM students s
        WHERE s.snuid <> %s
          AND NOT EXISTS (SELECT 1 FROM matches m WHERE m.is_active = 1 AND
                ((m.student_1 = s.snuid AND m.student_2 = %s) OR (m.student_2 = s.snuid AND m.student_1 = %s)))
          AND NOT EXISTS (SELECT 1 FROM matchrequests r WHERE
                (r.sender_id = %s AND r.receiver_id = s.snuid AND r.status IN ('pending','rejected'))
                OR (r.sender_id = s.snuid AND r.receiver_id = %s AND r.status = 'pending'))"""
    params = [me] * 5
    if search:
        like = f'%{search}%'
        sql += """ AND (s.name LIKE %s OR s.major LIKE %s OR EXISTS (
                     SELECT 1 FROM course_strengths cs JOIN courses c ON c.course = cs.course
                     WHERE cs.student_id = s.snuid AND (c.course LIKE %s OR c.course_name LIKE %s)))"""
        params += [like] * 4
    if sort == 'name':
        sql += ' ORDER BY s.name'
    else:
        sql += ' ORDER BY (s.major = (SELECT major FROM students WHERE snuid = %s)) DESC, s.name'
        params.append(me)
    return add_courses(rows(sql + f' LIMIT {int(limit)}', params))


def incoming():
    return add_courses(rows("""
        SELECT r.request_id, r.requested_on, s.snuid, s.name, s.year, s.major
        FROM matchrequests r JOIN students s ON s.snuid = r.sender_id
        WHERE r.receiver_id = %s AND r.status = 'pending' ORDER BY r.requested_on DESC""",
        (session['user_id'],)))


@app.route('/dashboard')
@login_required
def dashboard():
    me = session['user_id']
    count_waiting()
    stats = row("""SELECT
        (SELECT COUNT(*) FROM matchrequests WHERE sender_id=%s AND status='pending') AS sent,
        (SELECT COUNT(*) FROM matches WHERE (student_1=%s OR student_2=%s) AND is_active=1) AS matches,
        (SELECT COUNT(*) FROM course_strengths WHERE student_id=%s) AS courses""", (me, me, me, me))
    return render_template('dashboard.html', stats=stats, requests=incoming()[:3],
                           people=find_people(limit=4))


@app.route('/browse')
@login_required
def browse():
    count_waiting()
    search = request.args.get('q', '').strip()[:100]
    sort = 'name' if request.args.get('sort') == 'name' else 'major'
    return render_template('browse.html', people=find_people(search, sort), search=search, sort=sort)


# ── Requests and matches ─────────────────────────────────────────

@app.route('/send_request', methods=['POST'])
@login_required
def send_request():
    me, them = session['user_id'], request.form.get('receiver_id', '')
    person = row('SELECT snuid, name FROM students WHERE snuid=%s', (them,))
    if not person or them == me:
        abort(400)
    pair = sorted([me, them])
    sent = row('SELECT * FROM matchrequests WHERE sender_id=%s AND receiver_id=%s', (me, them))
    if row('SELECT 1 AS x FROM matches WHERE student_1=%s AND student_2=%s AND is_active=1', pair):
        flash(f"You're already matched with {person['name']}.", 'error')
    elif row("SELECT 1 AS x FROM matchrequests WHERE sender_id=%s AND receiver_id=%s AND status='pending'", (them, me)):
        flash(f"{person['name']} has already sent you a request. Accept it here.", 'success')
        return redirect(url_for('requests_page'))
    elif sent and sent['status'] in ('pending', 'rejected'):
        flash(f"You've already sent {person['name']} a request.", 'error')
    else:
        run("""INSERT INTO matchrequests (sender_id, receiver_id) VALUES (%s,%s)
               ON DUPLICATE KEY UPDATE status='pending', requested_on=NOW(), responded_on=NULL""", (me, them))
        db().commit()
        flash(f"Request sent to {person['name']}.", 'success')
    return redirect(url_for('browse'))


@app.route('/incoming_requests', endpoint='requests_page')
@login_required
def requests_page():
    count_waiting()
    sent = add_courses(rows("""
        SELECT r.requested_on, s.snuid, s.name, s.year, s.major
        FROM matchrequests r JOIN students s ON s.snuid = r.receiver_id
        WHERE r.sender_id = %s AND r.status = 'pending' ORDER BY r.requested_on DESC""", (session['user_id'],)))
    return render_template('requests.html', requests=incoming(), sent=sent)


@app.route('/respond_request', methods=['POST'])
@login_required
def respond_request():
    me, action = session['user_id'], request.form.get('action')
    if action not in ('accepted', 'rejected'):
        abort(400)
    req = row("""SELECT r.request_id, r.sender_id, s.name FROM matchrequests r
                 JOIN students s ON s.snuid = r.sender_id
                 WHERE r.request_id=%s AND r.receiver_id=%s AND r.status='pending'""",
              (request.form.get('request_id'), me))
    if not req:
        flash('That request is no longer open.', 'error')
        return redirect(url_for('requests_page'))
    run('UPDATE matchrequests SET status=%s, responded_on=NOW() WHERE request_id=%s', (action, req['request_id']))
    if action == 'accepted':
        run("""INSERT INTO matches (student_1, student_2) VALUES (%s,%s)
               ON DUPLICATE KEY UPDATE is_active=1, matched_on=NOW()""", sorted([me, req['sender_id']]))
    db().commit()
    if action == 'accepted':
        flash(f"You're matched with {req['name']}. Get in touch below.", 'success')
        return redirect(url_for('my_matches'))
    flash('Request declined.', 'success')
    return redirect(url_for('requests_page'))


@app.route('/my_matches')
@login_required
def my_matches():
    count_waiting()
    me = session['user_id']
    people = add_courses(rows("""
        SELECT m.match_id, m.matched_on, s.snuid, s.name, s.year, s.major, s.emailid, s.contact
        FROM matches m
        JOIN students s ON s.snuid = CASE WHEN m.student_1=%s THEN m.student_2 ELSE m.student_1 END
        WHERE (m.student_1=%s OR m.student_2=%s) AND m.is_active=1
        ORDER BY m.matched_on DESC""", (me, me, me)))
    return render_template('matches.html', people=people)


@app.route('/unmatch/<int:match_id>', methods=['POST'])
@login_required
def unmatch(match_id):
    me = session['user_id']
    match = row('SELECT * FROM matches WHERE match_id=%s AND (student_1=%s OR student_2=%s) AND is_active=1',
                (match_id, me, me))
    if not match:
        abort(404)
    a, b = match['student_1'], match['student_2']
    run('UPDATE matches SET is_active=0 WHERE match_id=%s', (match_id,))
    run("""UPDATE matchrequests SET status='unmatched'
           WHERE (sender_id=%s AND receiver_id=%s) OR (sender_id=%s AND receiver_id=%s)""", (a, b, b, a))
    db().commit()
    flash('Match ended.', 'success')
    return redirect(url_for('my_matches'))


# ── Account and courses ──────────────────────────────────────────

@app.route('/account')
@login_required
def account():
    count_waiting()
    student = row('SELECT * FROM students WHERE snuid=%s', (session['user_id'],))
    if not student:
        session.clear()
        return redirect(url_for('login'))
    add_courses([student])
    return render_template('account.html', student=student)


@app.route('/search_courses')
@login_required
def search_courses():
    q = request.args.get('q', '').strip()[:50]
    if not q:
        return jsonify([])
    return jsonify(rows("""SELECT course, course_name FROM courses
                           WHERE course LIKE %s OR course_name LIKE %s ORDER BY course LIMIT 10""",
                        (f'%{q}%', f'%{q}%')))


@app.route('/add_course_strength', methods=['POST'])
@login_required
def add_course_strength():
    code = re.sub(r'\s', '', request.form.get('course', '')).upper()
    name = request.form.get('course_name', '').strip()
    known = row('SELECT course FROM courses WHERE course=%s', (code,))
    if not re.fullmatch(r'[A-Z]{2,6}[0-9]{2,4}', code):
        flash('Enter a course code like CSD317.', 'error')
    elif not known and not 0 < len(name) <= 100:
        flash(f'{code} is new here. Add its name too.', 'error')
    else:
        if not known:
            run('INSERT IGNORE INTO courses (course, course_name) VALUES (%s,%s)', (code, name))
        run('INSERT IGNORE INTO course_strengths (student_id, course) VALUES (%s,%s)', (session['user_id'], code))
        db().commit()
        flash(f'{code} added.', 'success')
    return redirect(url_for('account'))


@app.route('/remove_course_strength', methods=['POST'])
@login_required
def remove_course_strength():
    run('DELETE FROM course_strengths WHERE student_id=%s AND course=%s',
        (session['user_id'], request.form.get('course', '')))
    db().commit()
    return redirect(url_for('account'))


if __name__ == '__main__':
    app.run(debug=True, port=5000)
