from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

import queries
from models import Comment, Internship, Like, Post, db
from routes.utils import get_page, role_required, user_role

feed_bp = Blueprint('feed', __name__)
student_required = role_required('student')

VISIBILITIES = ('Public', 'Campus', 'Private')


def _visible_post(post_id):
    """Load a post the current user may see. Private posts are author-only."""
    post = db.get_or_404(Post, post_id)
    is_author = user_role() == 'student' and post.student_id == current_user.student_id
    if post.visibility == 'Private' and not is_author:
        abort(404)
    return post


@feed_bp.route('/')
@login_required
def index():
    page = get_page()
    rows = db.session.execute(queries.public_feed(limit=page.fetch, offset=page.offset)).unique()
    return render_template('feed/index.html', posts=page.trim(rows), page=page)


@feed_bp.route('/post/create/<int:internship_id>', methods=['GET', 'POST'])
@login_required
@student_required
def create_post(internship_id):
    internship = db.get_or_404(Internship, internship_id)
    if internship.student_id != current_user.student_id:
        abort(403)
    if not internship.verified:
        flash('Only verified internships can be posted', 'warning')
        return redirect(url_for('student.view_internship', internship_id=internship_id))

    if request.method == 'POST':
        visibility = request.form.get('visibility', 'Public')
        if visibility not in VISIBILITIES:
            visibility = 'Public'
        try:
            db.session.add(Post(internship_id=internship_id,
                                student_id=current_user.student_id,
                                content=request.form.get('content'),
                                visibility=visibility))
            db.session.commit()
            flash('Post created successfully!', 'success')
            return redirect(url_for('feed.index'))
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception('create_post failed')
            flash('Could not create the post.', 'danger')
    return render_template('feed/create_post.html', internship=internship)


@feed_bp.route('/post/<int:post_id>')
@login_required
def view_post(post_id):
    post = _visible_post(post_id)
    user_liked = (user_role() == 'student' and
                  db.session.get(Like, (post_id, current_user.student_id)) is not None)
    return render_template('feed/view_post.html', post=post, user_liked=user_liked)


@feed_bp.route('/post/<int:post_id>/like', methods=['POST'])
@login_required
@student_required
def like_post(post_id):
    _visible_post(post_id)
    removed = db.session.execute(
        delete(Like).where(Like.post_id == post_id, Like.student_id == current_user.student_id)
    ).rowcount
    if removed:
        db.session.commit()
        flash('Post unliked', 'info')
    else:
        try:
            db.session.add(Like(post_id=post_id, student_id=current_user.student_id))
            db.session.commit()
            flash('Post liked!', 'success')
        except IntegrityError:
            # Composite primary key: a concurrent request already liked it.
            db.session.rollback()
    return redirect(url_for('feed.view_post', post_id=post_id))


@feed_bp.route('/post/<int:post_id>/comment', methods=['POST'])
@login_required
@student_required
def add_comment(post_id):
    _visible_post(post_id)
    text = (request.form.get('text') or '').strip()
    if not text:
        flash('Comment cannot be empty.', 'warning')
        return redirect(url_for('feed.view_post', post_id=post_id))
    db.session.add(Comment(post_id=post_id, student_id=current_user.student_id, text=text))
    db.session.commit()
    flash('Comment added!', 'success')
    return redirect(url_for('feed.view_post', post_id=post_id))


@feed_bp.route('/my-posts')
@login_required
@student_required
def my_posts():
    page = get_page()
    rows = db.session.execute(queries.student_posts(current_user.student_id,
                                                    limit=page.fetch, offset=page.offset)).unique()
    return render_template('feed/my_posts.html', posts=page.trim(rows), page=page)
