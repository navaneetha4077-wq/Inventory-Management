import os
import sqlite3
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
DB_PATH = os.path.join(BASE_DIR, "inventory.db")
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp"}

app = Flask(__name__)
app.secret_key = "change-me-in-production"
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 0,
            image TEXT
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_name TEXT NOT NULL,
            quantity_sold INTEGER NOT NULL,
            total_price REAL NOT NULL,
            sold_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


@app.route("/")
def index():
    conn = get_db()
    products = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    sales = conn.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 50").fetchall()
    revenue_row = conn.execute("SELECT COALESCE(SUM(total_price), 0) AS total FROM sales").fetchone()
    total_revenue = revenue_row["total"] if revenue_row else 0
    low_stock = [p for p in products if p["quantity"] < 5]
    conn.close()
    return render_template(
        "index.html",
        products=products,
        sales=sales,
        total_revenue=total_revenue,
        low_stock_count=len(low_stock),
    )


@app.route("/add", methods=["POST"])
def add_product():
    name = request.form.get("name", "").strip()
    category = request.form.get("category", "").strip()
    try:
        price = float(request.form.get("price", 0))
        quantity = int(request.form.get("quantity", 0))
    except ValueError:
        flash("Invalid price or quantity", "error")
        return redirect(url_for("index"))

    if not name or not category:
        flash("Name and category are required", "error")
        return redirect(url_for("index"))

    image_filename = None
    file = request.files.get("image")
    if file and file.filename and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        # Avoid collisions
        base, ext = os.path.splitext(filename)
        counter = 1
        save_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        while os.path.exists(save_path):
            filename = f"{base}_{counter}{ext}"
            save_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            counter += 1
        file.save(save_path)
        image_filename = filename

    conn = get_db()
    conn.execute(
        "INSERT INTO products (name, category, price, quantity, image) VALUES (?, ?, ?, ?, ?)",
        (name, category, price, quantity, image_filename),
    )
    conn.commit()
    conn.close()
    flash("Product added successfully", "success")
    return redirect(url_for("index"))


@app.route("/delete/<int:product_id>", methods=["POST"])
def delete_product(product_id):
    conn = get_db()
    row = conn.execute("SELECT image FROM products WHERE id = ?", (product_id,)).fetchone()
    if row and row["image"]:
        path = os.path.join(app.config["UPLOAD_FOLDER"], row["image"])
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
    conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
    conn.commit()
    conn.close()
    flash("Product deleted", "success")
    return redirect(url_for("index"))


@app.route("/update/<int:product_id>", methods=["POST"])
def update_quantity(product_id):
    try:
        quantity = int(request.form.get("quantity", 0))
    except ValueError:
        flash("Invalid quantity", "error")
        return redirect(url_for("index"))
    if quantity < 0:
        flash("Quantity cannot be negative", "error")
        return redirect(url_for("index"))
    conn = get_db()
    conn.execute("UPDATE products SET quantity = ? WHERE id = ?", (quantity, product_id))
    conn.commit()
    conn.close()
    flash("Quantity updated", "success")
    return redirect(url_for("index"))


@app.route("/sell/<int:product_id>", methods=["POST"])
def sell_product(product_id):
    try:
        qty = int(request.form.get("quantity_sold", 0))
    except ValueError:
        flash("Invalid sell quantity", "error")
        return redirect(url_for("index"))
    if qty <= 0:
        flash("Sell quantity must be greater than zero", "error")
        return redirect(url_for("index"))

    conn = get_db()
    product = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if not product:
        conn.close()
        flash("Product not found", "error")
        return redirect(url_for("index"))
    if product["quantity"] < qty:
        conn.close()
        flash(f"Not enough stock for {product['name']}", "error")
        return redirect(url_for("index"))

    new_qty = product["quantity"] - qty
    total = round(product["price"] * qty, 2)
    conn.execute("UPDATE products SET quantity = ? WHERE id = ?", (new_qty, product_id))
    conn.execute(
        "INSERT INTO sales (product_name, quantity_sold, total_price) VALUES (?, ?, ?)",
        (product["name"], qty, total),
    )
    conn.commit()
    conn.close()
    flash(f"Sold {qty} × {product['name']} for ${total:.2f}", "success")
    return redirect(url_for("index"))


@app.route("/api/analytics")
def analytics():
    conn = get_db()
    revenue = conn.execute("SELECT COALESCE(SUM(total_price), 0) AS total FROM sales").fetchone()["total"]
    units = conn.execute("SELECT COALESCE(SUM(quantity_sold), 0) AS u FROM sales").fetchone()["u"]
    top = conn.execute(
        "SELECT product_name, SUM(quantity_sold) AS qty, SUM(total_price) AS revenue "
        "FROM sales GROUP BY product_name ORDER BY revenue DESC LIMIT 5"
    ).fetchall()
    conn.close()
    return jsonify(
        {
            "total_revenue": revenue,
            "units_sold": units,
            "top_products": [dict(r) for r in top],
        }
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
