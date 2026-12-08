"""Shared, app-factory-initialized Flask extensions."""

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_mysqldb import MySQL
from flask_wtf.csrf import CSRFProtect

mysql = MySQL()
csrf = CSRFProtect()
limiter = Limiter(get_remote_address)
