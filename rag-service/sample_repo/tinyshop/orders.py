"""Order placement: turns a cart into a paid order."""
from cart import cart_total_cents
from db import get_connection
from payments import PaymentFailed, charge_card


def place_order(user_id: int, payment_token: str) -> int:
    """Charge the user for their cart, create the order, decrement stock and empty the cart."""
    total = cart_total_cents(user_id)
    if total == 0:
        raise ValueError("cart is empty")
    conn = get_connection()
    try:
        charge_card(payment_token, total)
    except PaymentFailed:
        conn.execute("INSERT INTO orders (user_id, total_cents, status) VALUES (?, ?, 'failed')", (user_id, total))
        conn.commit()
        raise
    cur = conn.execute("INSERT INTO orders (user_id, total_cents, status) VALUES (?, ?, 'paid')", (user_id, total))
    conn.execute(
        "UPDATE products SET stock = stock - (SELECT quantity FROM cart_items "
        "WHERE cart_items.product_id = products.id AND user_id = ?) "
        "WHERE id IN (SELECT product_id FROM cart_items WHERE user_id = ?)", (user_id, user_id)
    )
    conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))
    conn.commit()
    return cur.lastrowid


def list_orders(user_id: int) -> list[dict]:
    """Return every order placed by a user, newest first."""
    rows = get_connection().execute(
        "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC", (user_id,)
    ).fetchall()
    return [dict(r) for r in rows]
