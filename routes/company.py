from datetime import datetime

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import SQLAlchemyError

import queries
from models import Application, InternshipPosting, db
from routes.utils import get_page, role_required

company_bp = Blueprint('company', __name__)
company_required = role_required('company')

APPLICATION_STATUSES = ('Applied', 'UnderReview', 'Interview', 'Offer', 'Rejected', 'Withdrawn')


def _own_posting(posting_id):
    posting = db.get_or_404(InternshipPosting, posting_id)
    if posting.company_id != current_user.company_id:
        abort(403)
    return posting


@company_bp.route('/dashboard')
@login_required
@company_required
def dashboard():
    if current_user.verified_status != 'Verified':
        flash('Your company account is pending verification', 'warning')
    rows = db.session.execute(queries.company_postings(current_user.company_id)).all()
    postings = [posting for posting, _ in rows]
    application_counts = {posting.posting_id: count for posting, count in rows}
    return render_template('company/dashboard.html',
                           postings=postings,
                           application_counts=application_counts,
                           total_applications=sum(application_counts.values()),
                           verified_status=current_user.verified_status)


@company_bp.route('/postings')
@login_required
@company_required
def postings():
    rows = db.session.execute(queries.company_postings(current_user.company_id)).all()
    postings = [posting for posting, _ in rows]
    application_counts = {posting.posting_id: count for posting, count in rows}
    return render_template('company/postings.html', postings=postings,
                           application_counts=application_counts)


@company_bp.route('/posting/add', methods=['GET', 'POST'])
@login_required
@company_required
def add_posting():
    if current_user.verified_status != 'Verified':
        flash('Only verified companies can create postings', 'danger')
        return redirect(url_for('company.dashboard'))

    if request.method == 'POST':
        deadline_str = request.form.get('application_deadline')
        try:
            deadline = datetime.strptime(deadline_str, '%Y-%m-%d').date() if deadline_str else None
        except ValueError:
            flash('Please enter a valid deadline.', 'danger')
            return render_template('company/add_posting.html'), 400
        try:
            db.session.add(InternshipPosting(
                company_id=current_user.company_id,
                title=request.form.get('title'),
                description=request.form.get('description'),
                location=request.form.get('location'),
                duration=request.form.get('duration'),
                application_deadline=deadline,
                is_active=True,
            ))
            db.session.commit()
            flash('Posting created successfully!', 'success')
            return redirect(url_for('company.postings'))
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception('add_posting failed')
            flash('Could not create the posting. Check the form and try again.', 'danger')
    return render_template('company/add_posting.html')


@company_bp.route('/posting/<int:posting_id>')
@login_required
@company_required
def view_posting(posting_id):
    return render_template('company/view_posting.html', posting=_own_posting(posting_id))


@company_bp.route('/posting/<int:posting_id>/toggle', methods=['POST'])
@login_required
@company_required
def toggle_posting(posting_id):
    posting = _own_posting(posting_id)
    try:
        posting.is_active = not posting.is_active
        db.session.commit()
        flash(f"Posting {'activated' if posting.is_active else 'deactivated'} successfully!", 'success')
    except SQLAlchemyError:
        # t_posting_company_chk_biu rejects activation by unverified companies.
        db.session.rollback()
        flash('Could not change the posting. Only verified companies can have active postings.', 'danger')
    return redirect(url_for('company.postings'))


@company_bp.route('/applications')
@login_required
@company_required
def applications():
    page = get_page(50)
    stmt = queries.company_applications(current_user.company_id, limit=page.fetch, offset=page.offset)
    applications = page.trim(db.session.scalars(stmt).unique())
    return render_template('company/applications.html', applications=applications, page=page)


@company_bp.route('/application/<int:application_id>/status', methods=['POST'])
@login_required
@company_required
def update_application_status(application_id):
    application = db.get_or_404(Application, application_id)
    if application.posting.company_id != current_user.company_id:
        abort(403)
    new_status = request.form.get('status')
    if new_status not in APPLICATION_STATUSES:
        flash('Invalid application status.', 'danger')
        return redirect(url_for('company.applications'))
    application.status = new_status
    db.session.commit()
    flash(f'Application status updated to {new_status}', 'success')
    return redirect(url_for('company.applications'))
