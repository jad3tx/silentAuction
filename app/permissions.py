from functools import wraps

from flask import abort, g
from flask_login import current_user, login_required

from .extensions import db
from .models import Event


def event_access(level="member"):
    """Load <event_id> into g.event / g.member and enforce a permission level.

    level: "member" (any participant), "checkout" (manager or volunteer), "manage".
    The event owner is always treated as a manager.
    """

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(event_id, *args, **kwargs):
            event = db.session.get(Event, event_id) or abort(404)
            member = current_user.membership(event)
            if member is None:
                abort(404)
            if level == "manage" and not member.can_manage:
                abort(403)
            if level == "checkout" and not member.can_run_checkout:
                abort(403)
            g.event, g.member = event, member
            return view(event_id, *args, **kwargs)

        return wrapped

    return decorator
