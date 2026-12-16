from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from models import Administrator, Company, Mentor, Student, db
from routes.utils import is_safe_redirect

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/')
def index():
    if current_user.is_authenticated:
        if hasattr(current_user, 'student_id'):
            return redirect(url_for('student.dashboard'))
        elif hasattr(current_user, 'mentor_id'):
            return redirect(url_for('mentor.dashboard'))
        elif hasattr(current_user, 'admin_id'):
            return redirect(url_for('admin.dashboard'))
        elif hasattr(current_user, 'company_id'):
            return redirect(url_for('company.dashboard'))
    return render_template('index.html')

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('auth.index'))
    
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip()
        password = request.form.get('password') or ''
        role = request.form.get('role')
        
        user = None
        if role == 'STUDENT':
            user = Student.query.filter_by(email=email).first()
        elif role == 'MENTOR':
            user = Mentor.query.filter_by(email=email).first()
        elif role == 'ADMIN':
            user = Administrator.query.filter_by(email=email).first()
        elif role == 'COMPANY':
            user = Company.query.filter_by(email=email).first()
        
        if user and user.check_password(password):
            login_user(user)
            next_page = request.args.get('next')
            if is_safe_redirect(next_page):
                return redirect(next_page)
            
            if role == 'STUDENT':
                return redirect(url_for('student.dashboard'))
            elif role == 'MENTOR':
                return redirect(url_for('mentor.dashboard'))
            elif role == 'ADMIN':
                return redirect(url_for('admin.dashboard'))
            elif role == 'COMPANY':
                return redirect(url_for('company.dashboard'))
        flash('Invalid email or password', 'danger')
        return render_template('login.html'), 401

    return render_template('login.html')

@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('auth.index'))
    
    if request.method == 'POST':
        role = request.form.get('role')
        email = (request.form.get('email') or '').strip()
        name = request.form.get('name')
        password = request.form.get('password') or ''
        if len(password) < 8:
            flash('Password must be at least 8 characters.', 'danger')
            return render_template('register.html'), 400

        # Check if email already exists
        existing_user = (Student.query.filter_by(email=email).first() or
                        Mentor.query.filter_by(email=email).first() or
                        Administrator.query.filter_by(email=email).first() or
                        Company.query.filter_by(email=email).first())
        
        if existing_user:
            flash('Email already registered', 'danger')
            return redirect(url_for('auth.register'))
        
        try:
            if role == 'STUDENT':
                user = Student(
                    name=name,
                    email=email,
                    major=request.form.get('major'),
                    year=int(request.form.get('year')),
                    department=request.form.get('department'),
                    role='STUDENT'
                )
            elif role == 'COMPANY':
                user = Company(
                    name=name,
                    email=email,
                    industry=request.form.get('industry'),
                    verified_status='Pending'
                )
            else:
                flash('Invalid registration type', 'danger')
                return redirect(url_for('auth.register'))
            
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash('Registration successful! Please login.', 'success')
            return redirect(url_for('auth.login'))
        except IntegrityError:
            db.session.rollback()
            flash('That email or company name is already registered.', 'danger')
        except (ValueError, TypeError, SQLAlchemyError):
            db.session.rollback()
            current_app.logger.exception('registration failed')
            flash('Registration failed. Check the form and try again.', 'danger')
    
    return render_template('register.html')

@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    flash('You have been logged out', 'info')
    return redirect(url_for('auth.index'))


@auth_bp.route('/healthz')
def healthz():
    """Liveness/readiness probe: the app is up and the database answers."""
    db.session.execute(text('SELECT 1'))
    return {'status': 'ok'}
