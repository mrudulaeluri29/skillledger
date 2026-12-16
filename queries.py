"""The read queries behind the app's main pages.

Routes build their SELECTs here so that scripts/benchmark.py times exactly
the statements the application runs.
"""
from sqlalchemy import case, func, select
from sqlalchemy.orm import joinedload, selectinload

from models import (Application, Comment, Company, Internship, InternshipPosting, Like,
                    Mentor, Post, Skill, Student, StudentSkill, Verification)


# --- Mentor ---------------------------------------------------------------

def mentor_students(mentor_id):
    return (select(Student)
            .where(Student.mentor_id == mentor_id)
            .options(selectinload(Student.internships))
            .order_by(Student.name, Student.student_id))


def mentor_pending_count(mentor_id):
    return (select(func.count())
            .select_from(Verification)
            .where(Verification.mentor_id == mentor_id, Verification.status == 'Pending'))


def mentor_verifications(mentor_id, status=None, limit=50, offset=0):
    """Verifications assigned to a mentor, Pending first, with internship and student."""
    stmt = (select(Verification)
            .where(Verification.mentor_id == mentor_id)
            .options(joinedload(Verification.internship).joinedload(Internship.student)))
    if status:
        stmt = stmt.where(Verification.status == status)
    pending_first = case((Verification.status == 'Pending', 0), else_=1)
    return (stmt.order_by(pending_first, Verification.verification_id.desc())
            .limit(limit).offset(offset))


# --- Student --------------------------------------------------------------

def student_internships(student_id):
    return (select(Internship)
            .where(Internship.student_id == student_id)
            .order_by(Internship.start_date.desc(), Internship.internship_id.desc()))


def active_postings(limit=20, offset=0):
    return (select(InternshipPosting)
            .where(InternshipPosting.is_active.is_(True))
            .options(joinedload(InternshipPosting.company))
            .order_by(InternshipPosting.posting_id.desc())
            .limit(limit).offset(offset))


def student_applications(student_id):
    return (select(Application)
            .where(Application.student_id == student_id)
            .options(joinedload(Application.posting).joinedload(InternshipPosting.company))
            .order_by(Application.applied_on.desc()))


# --- Company --------------------------------------------------------------

def company_postings(company_id):
    app_count = (select(func.count()).where(Application.posting_id == InternshipPosting.posting_id)
                 .correlate(InternshipPosting).scalar_subquery())
    return (select(InternshipPosting, app_count.label('application_count'))
            .where(InternshipPosting.company_id == company_id)
            .order_by(InternshipPosting.posting_id.desc()))


def company_applications(company_id, limit=50, offset=0):
    return (select(Application)
            .join(Application.posting)
            .where(InternshipPosting.company_id == company_id)
            .options(joinedload(Application.posting),
                     joinedload(Application.student)
                     .selectinload(Student.skills).joinedload(StudentSkill.skill))
            .order_by(Application.applied_on.desc(), Application.application_id.desc())
            .limit(limit).offset(offset))


# --- Feed -----------------------------------------------------------------

def _post_counts():
    likes = (select(func.count()).where(Like.post_id == Post.post_id)
             .correlate(Post).scalar_subquery().label('like_count'))
    comments = (select(func.count()).where(Comment.post_id == Post.post_id)
                .correlate(Post).scalar_subquery().label('comment_count'))
    return likes, comments


def public_feed(limit=20, offset=0):
    """One page of the public feed with like and comment counts."""
    likes, comments = _post_counts()
    return (select(Post, likes, comments)
            .where(Post.visibility == 'Public')
            .options(joinedload(Post.author), joinedload(Post.internship))
            .order_by(Post.created_at.desc(), Post.post_id.desc())
            .limit(limit).offset(offset))


def student_posts(student_id, limit=20, offset=0):
    likes, comments = _post_counts()
    return (select(Post, likes, comments)
            .where(Post.student_id == student_id)
            .options(joinedload(Post.internship))
            .order_by(Post.created_at.desc(), Post.post_id.desc())
            .limit(limit).offset(offset))


# --- Admin ----------------------------------------------------------------

def admin_dashboard_counts():
    """All dashboard counters in one round trip."""
    def count(model, *where):
        return select(func.count()).select_from(model).where(*where).scalar_subquery()
    return select(
        count(Student).label('total_students'),
        count(Mentor).label('total_mentors'),
        count(Company).label('total_companies'),
        count(Internship).label('total_internships'),
        count(Internship, Internship.verified.is_(True)).label('verified_internships'),
        count(Verification, Verification.status == 'Pending').label('pending_verifications'),
        count(Company, Company.verified_status == 'Pending').label('pending_companies'),
    )


def admin_top_skills(limit=10):
    return (select(Skill.skill_name, func.count(StudentSkill.student_id).label('count'))
            .join(StudentSkill, StudentSkill.skill_id == Skill.skill_id)
            .group_by(Skill.skill_id, Skill.skill_name)
            .order_by(func.count(StudentSkill.student_id).desc(), Skill.skill_name)
            .limit(limit))


def admin_dept_internships():
    return (select(Student.department, func.count(Internship.internship_id).label('count'))
            .join(Internship, Internship.student_id == Student.student_id)
            .group_by(Student.department)
            .order_by(Student.department))


def admin_mentor_stats():
    return (select(Mentor.name,
                   func.count(Verification.verification_id).label('total'),
                   func.sum(case((Verification.status == 'Approved', 1), else_=0)).label('approved'))
            .join(Verification, Verification.mentor_id == Mentor.mentor_id)
            .group_by(Mentor.mentor_id)
            .order_by(func.count(Verification.verification_id).desc(), Mentor.name))


def admin_students(limit=50, offset=0):
    internship_count = (select(func.count()).where(Internship.student_id == Student.student_id)
                        .correlate(Student).scalar_subquery())
    return (select(Student, internship_count.label('internship_count'))
            .options(joinedload(Student.mentor))
            .order_by(Student.student_id)
            .limit(limit).offset(offset))


def admin_mentors(limit=50, offset=0):
    students = (select(func.count()).where(Student.mentor_id == Mentor.mentor_id)
                .correlate(Mentor).scalar_subquery())
    verifications = (select(func.count()).where(Verification.mentor_id == Mentor.mentor_id)
                     .correlate(Mentor).scalar_subquery())
    return (select(Mentor, students.label('student_count'), verifications.label('verification_count'))
            .order_by(Mentor.mentor_id)
            .limit(limit).offset(offset))


def admin_companies(limit=50, offset=0):
    postings = (select(func.count()).where(InternshipPosting.company_id == Company.company_id)
                .correlate(Company).scalar_subquery())
    pending_first = case((Company.verified_status == 'Pending', 0), else_=1)
    return (select(Company, postings.label('posting_count'))
            .order_by(pending_first, Company.company_id)
            .limit(limit).offset(offset))


def admin_skills():
    usage = (select(func.count()).where(StudentSkill.skill_id == Skill.skill_id)
             .correlate(Skill).scalar_subquery())
    return select(Skill, usage.label('student_count')).order_by(Skill.category, Skill.skill_name)
