"""没有资料时自动找书：只取合法公开的全文，找不到就如实停止。"""
from .finder import CatalogsUnreachable, FindResult, enough, find_books
from .models import BookHit, BookLead, Found, Rights, Tried

__all__ = ["BookHit", "BookLead", "CatalogsUnreachable", "FindResult", "Found", "Rights", "Tried", "enough", "find_books"]
