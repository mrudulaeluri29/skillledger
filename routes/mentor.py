from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError

import queries
from models import Verification, db, utcnow
from routes.utils import get_page, role_required

mentor_bp = Blueprint('mentor', __name__)
mentor_required = role_required('mentor')


@mentor_bp.route('/dashboard')
@login_required
@mentor_required
def dashboard():
    students = db.session.scalars(queries.mentor_students(current_user.mentor_id)).all()
    pending_verifications = db.session.scalar(queries.mentor_pending_count(current_user.mentor_id))
    return render_template('mentor/dashboard.html',
                           students=students,
                           pending_verifications=pending_verifications)


@mentor_bp.route('/students')
@login_required
@mentor_required
def students():
    students = db.session.scalars(queries.mentor_students(current_user.mentor_id)).all()
    return render_template('mentor/students.html', students=students)


@mentor_bp.route('/verifications')
@login_required
@mentor_required
def verifications():
    page = get_page()
    status = request.args.get('status')
    if status not in ('Pending', 'Approved', 'Rejected'):
        status = None
    stmt = queries.mentor_verifications(current_user.mentor_id, status=status,
                                        limit=page.fetch, offset=page.offset)
    verifications = page.trim(db.session.scalars(stmt).unique())
    return render_template('mentor/verifications.html', verifications=verifications,
                           page=page, status=status)


@mentor_bp.route('/verification/<int:verification_id>')
@login_required
@mentor_required
def view_verification(verification_id):
    verification = _load_own_verification(verification_id)
    return render_template('mentor/view_verification.html', verification=verification)


def _decide(verification_id, status, rating=None, comments=''):
    """Move a Pending verification to a final status.

    The UPDATE is conditional on status = 'Pending' so a double submit or two
    concurrent requests cannot decide twice. The ledger entry is appended by
    the database trigger on verification (see db/schema.sql), in the same
    transaction as this update.
    """
    result = db.session.execute(
        update(Verification)
        .where(Verification.verification_id == verification_id,
               Verification.mentor_id == current_user.mentor_id,
               Verification.status == 'Pending')
        .values(status=status, rating=rating, comments=comments, verified_on=utcnow())
    )
    db.session.commit()
    return result.rowcount == 1


def _load_own_verification(verification_id):
    verification = db.get_or_404(Verification, verification_id)
    if verification.mentor_id != current_user.mentor_id:
        abort(403)
    return verification


@mentor_bp.route('/verification/<int:verification_id>/approve', methods=['POST'])
@login_required
@mentor_required
def approve_verification(verification_id):
    _load_own_verification(verification_id)
    try:
        rating = int(request.form.get('rating', ''))
    except ValueError:
        rating = None
    if rating is None or not 1 <= rating <= 5:
        flash('Please give a rating between 1 and 5.', 'danger')
        return redirect(url_for('mentor.view_verification', verification_id=verification_id))

    try:
        if _decide(verification_id, 'Approved', rating, request.form.get('comments', '')):
            flash('Internship verified successfully!', 'success')
        else:
            flash('This verification has already been decided.', 'warning')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('approve failed for verification %s', verification_id)
        flash('Could not verify the internship. Please try again.', 'danger')
    return redirect(url_for('mentor.verifications'))


@mentor_bp.route('/verification/<int:verification_id>/reject', methods=['POST'])
@login_required
@mentor_required
def reject_verification(verification_id):
    _load_own_verification(verification_id)
    try:
        if _decide(verification_id, 'Rejected', None, request.form.get('comments', '')):
            flash('Internship rejected', 'info')
        else:
            flash('This verification has already been decided.', 'warning')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('reject failed for verification %s', verification_id)
        flash('Could not reject the internship. Please try again.', 'danger')
    return redirect(url_for('mentor.verifications'))
