from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import login_required
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

import queries
from ledger import verify_chain_sql
from models import Company, Mentor, Skill, Student, VerificationLedger, db
from routes.utils import get_page, role_required

admin_bp = Blueprint('admin', __name__)
admin_required = role_required('admin')

COMPANY_STATUSES = ('Pending', 'Verified', 'Suspended')


@admin_bp.route('/dashboard')
@login_required
@admin_required
def dashboard():
    counts = db.session.execute(queries.admin_dashboard_counts()).one()._asdict()
    return render_template('admin/dashboard.html', **counts)


@admin_bp.route('/analytics')
@login_required
@admin_required
def analytics():
    return render_template('admin/analytics.html',
                           top_skills=db.session.execute(queries.admin_top_skills()).all(),
                           dept_internships=db.session.execute(queries.admin_dept_internships()).all(),
                           mentor_stats=db.session.execute(queries.admin_mentor_stats()).all())


@admin_bp.route('/students')
@login_required
@admin_required
def students():
    page = get_page(50)
    rows = page.trim(db.session.execute(queries.admin_students(limit=page.fetch, offset=page.offset)))
    mentors = db.session.execute(
        select(Mentor.mentor_id, Mentor.name, Mentor.department).order_by(Mentor.name)).all()
    return render_template('admin/students.html', students=rows, mentors=mentors, page=page)


@admin_bp.route('/mentors')
@login_required
@admin_required
def mentors():
    page = get_page(50)
    rows = page.trim(db.session.execute(queries.admin_mentors(limit=page.fetch, offset=page.offset)))
    return render_template('admin/mentors.html', mentors=rows, page=page)


@admin_bp.route('/mentor/add', methods=['GET', 'POST'])
@login_required
@admin_required
def add_mentor():
    if request.method == 'POST':
        password = request.form.get('password') or ''
        if len(password) < 8:
            flash('Password must be at least 8 characters.', 'danger')
            return render_template('admin/add_mentor.html'), 400
        try:
            mentor = Mentor(name=request.form.get('name'),
                            email=(request.form.get('email') or '').strip().lower(),
                            department=request.form.get('department'),
                            designation=request.form.get('designation'),
                            role='MENTOR')
            mentor.set_password(password)
            db.session.add(mentor)
            db.session.commit()
            flash('Mentor added successfully!', 'success')
            return redirect(url_for('admin.mentors'))
        except IntegrityError:
            db.session.rollback()
            flash('A mentor with that email already exists.', 'danger')
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception('add_mentor failed')
            flash('Could not add the mentor.', 'danger')
    return render_template('admin/add_mentor.html')


@admin_bp.route('/student/<int:student_id>/assign_mentor', methods=['POST'])
@login_required
@admin_required
def assign_mentor(student_id):
    student = db.get_or_404(Student, student_id)
    mentor_id = request.form.get('mentor_id')
    try:
        student.mentor_id = int(mentor_id) if mentor_id else None
        db.session.commit()
        flash('Mentor assigned successfully!', 'success')
    except (ValueError, SQLAlchemyError):
        db.session.rollback()
        flash('Could not assign that mentor.', 'danger')
    return redirect(request.referrer if request.referrer and request.referrer.startswith(request.host_url)
                    else url_for('admin.students'))


@admin_bp.route('/companies')
@login_required
@admin_required
def companies():
    page = get_page(50)
    rows = page.trim(db.session.execute(queries.admin_companies(limit=page.fetch, offset=page.offset)))
    return render_template('admin/companies.html', companies=rows, page=page)


@admin_bp.route('/company/<int:company_id>/verify', methods=['POST'])
@login_required
@admin_required
def verify_company(company_id):
    company = db.get_or_404(Company, company_id)
    status = request.form.get('status')
    if status not in COMPANY_STATUSES:
        flash('Invalid company status.', 'danger')
        return redirect(url_for('admin.companies'))
    company.verified_status = status
    db.session.commit()
    flash(f'Company status updated to {status}', 'success')
    return redirect(url_for('admin.companies'))


@admin_bp.route('/skills')
@login_required
@admin_required
def skills():
    rows = db.session.execute(queries.admin_skills()).all()
    return render_template('admin/skills.html', skills=rows)


@admin_bp.route('/skill/add', methods=['POST'])
@login_required
@admin_required
def add_skill():
    try:
        db.session.add(Skill(skill_name=request.form.get('skill_name'),
                             category=request.form.get('category')))
        db.session.commit()
        flash('Skill added successfully!', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('That skill already exists.', 'danger')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('add_skill failed')
        flash('Could not add the skill.', 'danger')
    return redirect(url_for('admin.skills'))


@admin_bp.route('/ledger')
@login_required
@admin_required
def ledger():
    """Show whether the verification ledger hash chain is intact."""
    report = verify_chain_sql(db.session.connection())
    recent = db.session.scalars(
        select(VerificationLedger).order_by(VerificationLedger.chain_seq.desc()).limit(20)).all()
    return render_template('admin/ledger.html', report=report, recent=recent)
