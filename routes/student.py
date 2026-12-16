from datetime import datetime

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

import queries
from models import Application, Certificate, Internship, InternshipPosting, Skill, StudentSkill, Verification, db
from routes.utils import get_page, role_required

student_bp = Blueprint('student', __name__)
student_required = role_required('student')

PROFICIENCY_LEVELS = {'Beginner': 1, 'Intermediate': 2, 'Advanced': 3, 'Expert': 4}


def _parse_date(value):
    return datetime.strptime(value or '', '%Y-%m-%d').date()


def _own_internship(internship_id):
    internship = db.get_or_404(Internship, internship_id)
    if internship.student_id != current_user.student_id:
        flash('Access denied', 'danger')
        return None
    return internship


@student_bp.route('/dashboard')
@login_required
@student_required
def dashboard():
    internships = db.session.scalars(queries.student_internships(current_user.student_id)).all()
    pending_count = sum(1 for i in internships if i.status == 'Submitted')
    verified_count = sum(1 for i in internships if i.verified)
    postings = db.session.scalars(queries.active_postings(limit=5)).all()
    return render_template('student/dashboard.html',
                           internships=internships,
                           pending_count=pending_count,
                           verified_count=verified_count,
                           postings=postings)


@student_bp.route('/internships')
@login_required
@student_required
def internships():
    internships = db.session.scalars(queries.student_internships(current_user.student_id)).all()
    return render_template('student/internships.html', internships=internships)


@student_bp.route('/internship/add', methods=['GET', 'POST'])
@login_required
@student_required
def add_internship():
    if request.method == 'POST':
        try:
            start_date = _parse_date(request.form.get('start_date'))
            end_date = _parse_date(request.form.get('end_date'))
        except ValueError:
            flash('Please enter valid start and end dates.', 'danger')
            return render_template('student/add_internship.html'), 400
        if end_date < start_date:
            flash('End date cannot be before start date.', 'danger')
            return render_template('student/add_internship.html'), 400
        try:
            internship = Internship(
                student_id=current_user.student_id,
                organization=request.form.get('organization'),
                position=request.form.get('position'),
                start_date=start_date,
                end_date=end_date,
                description=request.form.get('description'),
                status='Draft',
            )
            db.session.add(internship)
            db.session.commit()
            flash('Internship added successfully!', 'success')
            return redirect(url_for('student.internships'))
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception('add_internship failed')
            flash('Could not add the internship. Check the form and try again.', 'danger')
    return render_template('student/add_internship.html')


@student_bp.route('/internship/<int:internship_id>')
@login_required
@student_required
def view_internship(internship_id):
    internship = _own_internship(internship_id)
    if internship is None:
        return redirect(url_for('student.internships'))
    return render_template('student/view_internship.html', internship=internship)


@student_bp.route('/internship/<int:internship_id>/delete', methods=['POST'])
@login_required
@student_required
def delete_internship(internship_id):
    """Delete a Draft internship.

    Only Drafts can be deleted: once submitted, an internship has a
    verification, and once decided it has ledger entries, which the database
    protects (ON DELETE RESTRICT and the verification guard trigger).
    """
    internship = _own_internship(internship_id)
    if internship is None:
        return redirect(url_for('student.internships'))
    if internship.status != 'Draft':
        flash('Only draft internships can be deleted.', 'warning')
        return redirect(url_for('student.view_internship', internship_id=internship_id))
    try:
        db.session.delete(internship)
        db.session.commit()
        flash('Draft internship deleted.', 'success')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('delete_internship failed')
        flash('Could not delete the internship.', 'danger')
    return redirect(url_for('student.internships'))


@student_bp.route('/internship/<int:internship_id>/submit', methods=['POST'])
@login_required
@student_required
def submit_internship(internship_id):
    internship = _own_internship(internship_id)
    if internship is None:
        return redirect(url_for('student.internships'))
    if not current_user.mentor_id:
        flash('You need to be assigned a mentor before submitting', 'warning')
        return redirect(url_for('student.view_internship', internship_id=internship_id))
    if internship.status != 'Draft':
        flash('This internship has already been submitted.', 'warning')
        return redirect(url_for('student.view_internship', internship_id=internship_id))
    try:
        db.session.add(Verification(internship_id=internship.internship_id,
                                    mentor_id=current_user.mentor_id,
                                    status='Pending'))
        db.session.commit()
        flash('Internship submitted for verification!', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('This internship has already been submitted.', 'warning')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('submit_internship failed')
        flash('Could not submit the internship.', 'danger')
    return redirect(url_for('student.view_internship', internship_id=internship_id))


@student_bp.route('/internship/<int:internship_id>/certificate', methods=['POST'])
@login_required
@student_required
def add_certificate(internship_id):
    internship = _own_internship(internship_id)
    if internship is None:
        return redirect(url_for('student.internships'))
    try:
        issue_date = _parse_date(request.form.get('issue_date'))
    except ValueError:
        flash('Please enter a valid issue date.', 'danger')
        return redirect(url_for('student.view_internship', internship_id=internship_id))
    try:
        db.session.add(Certificate(
            internship_id=internship_id,
            file_link=request.form.get('file_link'),
            issue_date=issue_date,
            certificate_type=request.form.get('certificate_type'),
            issuer=request.form.get('issuer'),
        ))
        db.session.commit()
        flash('Certificate added successfully!', 'success')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('add_certificate failed')
        flash('Could not add the certificate.', 'danger')
    return redirect(url_for('student.view_internship', internship_id=internship_id))


@student_bp.route('/skills')
@login_required
@student_required
def skills():
    student_skills = StudentSkill.query.filter_by(student_id=current_user.student_id).all()
    all_skills = db.session.scalars(select(Skill).order_by(Skill.skill_name)).all()
    return render_template('student/skills.html', student_skills=student_skills, all_skills=all_skills)


@student_bp.route('/skills/add', methods=['POST'])
@login_required
@student_required
def add_skill():
    try:
        skill_id = int(request.form.get('skill_id', ''))
    except ValueError:
        flash('Please choose a skill.', 'danger')
        return redirect(url_for('student.skills'))
    proficiency = PROFICIENCY_LEVELS.get(request.form.get('proficiency_level'), 1)
    try:
        existing = db.session.get(StudentSkill, (current_user.student_id, skill_id))
        if existing:
            existing.proficiency_level = proficiency
        else:
            db.session.add(StudentSkill(student_id=current_user.student_id,
                                        skill_id=skill_id,
                                        proficiency_level=proficiency))
        db.session.commit()
        flash('Skill added/updated successfully!', 'success')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('add_skill failed')
        flash('Could not add the skill.', 'danger')
    return redirect(url_for('student.skills'))


@student_bp.route('/skills/remove/<int:skill_id>', methods=['POST'])
@login_required
@student_required
def remove_skill(skill_id):
    student_skill = db.get_or_404(StudentSkill, (current_user.student_id, skill_id))
    db.session.delete(student_skill)
    db.session.commit()
    flash('Skill removed successfully!', 'success')
    return redirect(url_for('student.skills'))


@student_bp.route('/postings')
@login_required
@student_required
def view_postings():
    page = get_page()
    postings = page.trim(db.session.scalars(queries.active_postings(limit=page.fetch, offset=page.offset)))
    posting_ids = [p.posting_id for p in postings]
    applications = db.session.scalars(
        select(Application).where(Application.student_id == current_user.student_id,
                                  Application.posting_id.in_(posting_ids))
    ).all() if posting_ids else []
    application_dict = {a.posting_id: a for a in applications}
    return render_template('student/postings.html', postings=postings,
                           application_dict=application_dict, page=page)


@student_bp.route('/posting/<int:posting_id>/apply', methods=['POST'])
@login_required
@student_required
def apply_posting(posting_id):
    posting = db.get_or_404(InternshipPosting, posting_id)
    if not posting.is_active:
        flash('This posting is no longer accepting applications.', 'warning')
        return redirect(url_for('student.view_postings'))
    try:
        db.session.add(Application(posting_id=posting_id,
                                   student_id=current_user.student_id,
                                   status='Applied'))
        db.session.commit()
        flash('Application submitted successfully!', 'success')
    except IntegrityError:
        # uq_app_unique: one application per student per posting.
        db.session.rollback()
        flash('You have already applied to this posting', 'warning')
    return redirect(url_for('student.view_postings'))


@student_bp.route('/applications')
@login_required
@student_required
def applications():
    applications = db.session.scalars(queries.student_applications(current_user.student_id)).all()
    return render_template('student/applications.html', applications=applications)
