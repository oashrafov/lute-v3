"Language queries."

from sqlalchemy import select
from sqlalchemy.sql.functions import coalesce, count

from lute.models.book import Book
from lute.models.language import Language
from lute.models.term import Term


def language_list(session):
    "All languages with their book and term counts, by name."
    books = (
        select(Book.language_id.label("language_id"), count(Book.id).label("n"))
        .group_by(Book.language_id)
        .subquery()
    )
    terms = (
        select(Term.language_id.label("language_id"), count(Term.id).label("n"))
        .where(Term.status != 0)
        .group_by(Term.language_id)
        .subquery()
    )
    query = (
        select(
            Language.id,
            Language.name,
            Language.right_to_left,
            coalesce(books.c.n, 0).label("book_count"),
            coalesce(terms.c.n, 0).label("term_count"),
        )
        .outerjoin(books, books.c.language_id == Language.id)
        .outerjoin(terms, terms.c.language_id == Language.id)
        .order_by(Language.name)
    )
    return session.execute(query).all()
