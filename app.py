import requests
import os
from dotenv import load_dotenv
from flask import Flask, render_template, request
import mysql.connector

load_dotenv()

# Database connection
con = mysql.connector.connect(
    host=os.getenv("DB_HOST"),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    database=os.getenv("DB_DATABASE")
)

API_KEY = os.getenv("NINJA_API_KEY")

if not API_KEY:
    raise ValueError("API key not found. Check your .env file.")

API_URL = "https://api.api-ninjas.com/v1/quotes"

headers = {
    "X-Api-Key": API_KEY
}

app = Flask(__name__)


def ensure_registration_table():
    """Ensure the `registration` table and required columns exist.
    This will create the table if it doesn't exist and add missing columns.
    It also ensures commonly-misconfigured columns (e.g., a NOT NULL `name` without a default)
    are made nullable with a safe default to avoid INSERT failures like 1364.
    """
    cursor = con.cursor()
    # Create table if it does not exist
    cursor.execute("SHOW TABLES LIKE 'registration'")
    if cursor.fetchone() is None:
        cursor.execute("""
            CREATE TABLE registration (
                id INT AUTO_INCREMENT PRIMARY KEY,
                username VARCHAR(255),
                email VARCHAR(255),
                password VARCHAR(255)
            )
        """)
        con.commit()
    else:
        # Ensure required columns exist and add any that are missing
        for col in ("username", "email", "password"):
            cursor.execute("SHOW COLUMNS FROM registration LIKE %s", (col,))
            if cursor.fetchone() is None:
                cursor.execute(f"ALTER TABLE registration ADD COLUMN {col} VARCHAR(255)")
                con.commit()

        # Check for a legacy 'name' column or other NOT NULL columns without defaults
        for col in ("name", "username", "email", "password"):
            cursor.execute("SHOW COLUMNS FROM registration LIKE %s", (col,))
            row = cursor.fetchone()
            if row is not None:
                # row fields: Field, Type, Null, Key, Default, Extra
                null_allowed = row[2]
                default_val = row[4]
                if null_allowed == 'NO' and default_val is None:
                    # Make the column nullable with a safe default to avoid 1364 errors
                    cursor.execute(f"ALTER TABLE registration MODIFY {col} VARCHAR(255) NULL DEFAULT ''")
                    con.commit()
    cursor.close()


def generate_ai_quote():
    response = requests.get(API_URL, headers=headers)
    data = response.json()

    if isinstance(data, list) and len(data) > 0:
        quote = data[0]["quote"]
        author = data[0]["author"]
        return quote, author
    else:
        return "No quote received", "Unknown"

# FIX 1: pass quote and author
@app.route("/")
def home_page():
    quote, author = generate_ai_quote()
    return render_template("home.html", quote=quote, author=author)

@app.route("/index")
def home():
    quote, author = generate_ai_quote()
    return render_template(
        "index.html",
        quote=quote,
        author=author
    )

@app.route("/registration", methods=["GET", "POST"])
def registration():
    if request.method == "POST":
        username = request.form["username"]
        email = request.form["email"]
        password = request.form["password"]

        # Ensure table and required columns exist before inserting
        try:
            ensure_registration_table()
        except mysql.connector.Error as e:
            return ("Database error while ensuring registration schema: " + str(e)), 500

        cursor = con.cursor()
        try:
            cursor.execute(
                "INSERT INTO registration (username, email, password) VALUES (%s, %s, %s)",
                (username, email, password)
            )
            con.commit()
        except mysql.connector.Error as e:
            con.rollback()
            cursor.close()
            # Handle missing column schema errors specifically
            if getattr(e, 'errno', None) == 1054 or 'Unknown column' in str(e):
                return ("Database schema error: required columns may be missing. "
                        "I attempted to create missing columns automatically; "
                        "if this fails, please run the following SQL in your DB: "
                        "CREATE TABLE IF NOT EXISTS registration (id INT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(255), email VARCHAR(255), password VARCHAR(255));"), 500

            # Handle missing default (1364) for columns like 'name'
            if getattr(e, 'errno', None) == 1364 or "doesn't have a default value" in str(e) or "doesn't have a default" in str(e):
                try:
                    alt_cursor = con.cursor()
                    alt_cursor.execute("ALTER TABLE registration MODIFY name VARCHAR(255) NULL DEFAULT ''")
                    con.commit()
                    alt_cursor.close()
                except mysql.connector.Error as e2:
                    con.rollback()
                    return ("Database schema error while attempting to fix 'name' column: " + str(e2)), 500

                # Retry the insert once after attempting to fix the schema
                try:
                    retry_cursor = con.cursor()
                    retry_cursor.execute(
                        "INSERT INTO registration (username, email, password) VALUES (%s, %s, %s)",
                        (username, email, password)
                    )
                    con.commit()
                    retry_cursor.close()
                    return "Registration successful!"
                except mysql.connector.Error as e3:
                    con.rollback()
                    return ("Database error after attempting schema fix: " + str(e3)), 500

            return "Database error: " + str(e), 500
        cursor.close()

        return "Registration successful!"

    return render_template("registration.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        cursor = con.cursor()
        cursor.execute(
            "SELECT * FROM registration WHERE email = %s AND password = %s",
            (email, password)
        )
        user = cursor.fetchone()
        cursor.close()

        if user:
            return "Login successful!"
        else:
            return "Invalid email or password."
    return render_template("login.html")

if __name__ == "__main__":
    app.run(debug=True)