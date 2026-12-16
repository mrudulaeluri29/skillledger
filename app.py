import os

from flask import Flask
from flask_login import LoginManager

from config import Config

login_manager = LoginManager()


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config())
    if overrides:
        app.config.update(overrides)

    from models import db
    db.init_app(app)

    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'

    from models import Student, Mentor, Administrator, Company

    loaders = {
        'student': Student,
        'mentor': Mentor,
        'admin': Administrator,
        'company': Company,
    }

    @login_manager.user_loader
    def load_user(user_id):
        user_type, _, user_id_num = user_id.partition('_')
        model = loaders.get(user_type)
        if model is None or not user_id_num.isdigit():
            return None
        return db.session.get(model, int(user_id_num))

    from routes.auth import auth_bp
    from routes.student import student_bp
    from routes.mentor import mentor_bp
    from routes.admin import admin_bp
    from routes.company import company_bp
    from routes.feed import feed_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp, url_prefix='/student')
    app.register_blueprint(mentor_bp, url_prefix='/mentor')
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(company_bp, url_prefix='/company')
    app.register_blueprint(feed_bp, url_prefix='/feed')

    return app


if __name__ == '__main__':
    app = create_app()
    app.run(
        debug=app.config['DEBUG'],
        host=os.environ.get('HOST', '127.0.0.1'),
        port=int(os.environ.get('PORT', '5000')),
    )
