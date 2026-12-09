"""Shopping cart operations."""
from db import get_connection


class CartError(Exception):
    """Raised when a cart operation is invalid."""


def add_to_cart(user_id: int, product_id: int, quantity: int = 1) -> None:
    """Add a product to the user's cart, checking that enough stock exists."""
    if quantity < 1:
        raise CartError("quantity must be positive")
    conn = get_connection()
    stock = conn.execute("SELECT stock FROM products WHERE id = ?", (product_id,)).fetchone()
    if stock is None or stock["stock"] < quantity:
        raise CartError("not enough stock")
    conn.execute(
        "INSERT INTO cart_items (user_id, product_id, quantity) VALUES (?, ?, ?)",
        (user_id, product_id, quantity),
    )
    conn.commit()


def remove_from_cart(user_id: int, product_id: int) -> None:
    """Remove a product from the user's cart."""
    conn = get_connection()
    conn.execute("DELETE FROM cart_items WHERE user_id = ? AND product_id = ?", (user_id, product_id))
    conn.commit()


def cart_total_cents(user_id: int) -> int:
    """Sum the price of every item in the cart in cents."""
    rows = get_connection().execute(
        "SELECT p.price_cents, c.quantity FROM cart_items c JOIN products p ON p.id = c.product_id "
        "WHERE c.user_id = ?", (user_id,)
    ).fetchall()
    return sum(r["price_cents"] * r["quantity"] for r in rows)
