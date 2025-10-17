import sqlite3
import re
import json
from flask import Flask, render_template, session, redirect, url_for, request, flash
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import datetime

# Initialize the Flask application
app = Flask(__name__)

# Secret Key
app.config["SECRET_KEY"] = "plastic"

# Function to start a db connection
def get_db_connection():
    """Establishes a connection to the database."""
    db = sqlite3.connect('database.db')
    db.row_factory = sqlite3.Row # Allows accessing columns by name
    return db

# Function to create login_required routes
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if session.get("user_id") is None:
            flash("Login required", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function

# Email Regex for Validation
EMAIL_REGEX = re.compile(r'[^@]+@[^@]+\.[^@]+')

# Home Page
@app.route("/")
def index():
    # Get search query and sort order from URL parameters
    query = request.args.get("q")
    sort = request.args.get("sort")

    db = get_db_connection()
    try:
        # Start with base SQL query
        sql_query = "SELECT * FROM places"
        params = []

        # Add search functionality
        if query:
            sql_query += " WHERE name LIKE ? OR location LIKE ?"
            params.extend([f"%{query}%", f"%{query}%"])

        # Add sorting functionality
        if sort == "asc":
            sql_query += " ORDER BY plastic_rating ASC"
        elif sort == "desc":
            sql_query += " ORDER BY plastic_rating DESC"

        # Execute the final query
        places = db.execute(sql_query, params).fetchall()
        
        # Pass the results and current search terms to the template
        return render_template("index.html", places=places, query=query, sort=sort)
    finally:
        db.close()

# Place Page
@app.route("/place/<int:place_id>", methods=["GET", "POST"])
def place_page(place_id):
    # Display details for a single place.
    db = get_db_connection()
    try:

        if request.method == "POST":
            review_text = request.form.get("review")

            # A user must be logged in to post a review
            if not session.get("user_id"):
                flash("You must be logged in to post a review.", "danger")
                return redirect(url_for("login"))

            if not review_text:
                flash("Review cannot be empty.", "danger")
            else:
                user_id = session["user_id"]
                db.execute(
                    "INSERT INTO reviews (review, user_id, place_id) VALUES (?, ?, ?)",
                    (review_text, user_id, place_id)
                )
                db.commit()
                flash("Review added successfully!", "success")
            
                # Redirect back to the same page to show the new review (PRG Pattern)
                return redirect(url_for("place_page", place_id=place_id))
        
        # Fetch place details and the name of the user who added it
        place = db.execute(
            """
            SELECT p.id, p.name, p.location, p.plastic_rating, p.disposables, p.updated_at, u.name AS owner_name
            FROM places p
            JOIN users u ON p.user_id = u.id
            WHERE p.id = ?
            """,
            (place_id,)
        ).fetchone()

        if not place:
            flash("Place not found.", "danger")
            return redirect(url_for("index"))
        
        # Fetch all reviews for this place, including the reviewer's name
        reviews = db.execute(
            """
            SELECT r.review, u.name AS reviewer_name
            FROM reviews r
            JOIN users u ON r.user_id = u.id
            WHERE r.place_id = ?
            ORDER BY r.id DESC
            """,
            (place_id,)
        ).fetchall()

        disposables_list = []
        if place["disposables"]: 
            disposables_list = json.loads(place["disposables"])
        
        # We need the current user's ID to check if they own the place or not
        current_user_id = session.get("user_id")

        return render_template("place.html", 
                                place=place, 
                                reviews=reviews, 
                                current_user_id=current_user_id,
                                disposables=disposables_list)
    finally:
        db.close()

# Edit place page Page
@app.route("/edit_place/<int:place_id>", methods=["GET", "POST"])
@login_required
def edit_place(place_id):
    db = get_db_connection()
    try:
        place = db.execute("SELECT * FROM places WHERE id = ?", (place_id,)).fetchone()

        print("Columns the app can see:", place.keys()) 

        if not place:
            flash("Place not found.", "danger")
            db.close()
            return redirect(url_for("index"))

        if request.method == "POST":
            # 1. GET DATA
            disposables_checked = request.form.getlist("disposables")
            review_text = request.form.get("review")

            # 2. VALIDATE
            if not disposables_checked:
                flash("Please select at least one disposable item.", "danger")
                return redirect(url_for("edit_place", place_id=place_id))
            
            if not review_text or len(review_text) < 100:
                flash("A review of at least 100 characters is required to update disposables.", "danger")
                return redirect(url_for("edit_place", place_id=place_id))
                
            # 3. CALCULATE NEW RATING
            count = len(disposables_checked)
            if count <= 1:
                new_rating = 10
            elif count == 2:
                new_rating = 9
            elif count == 3:
                new_rating = 8
            elif count == 4:
                new_rating = 7
            elif count == 5:
                new_rating = 6
            elif count == 6:
                new_rating = 5
            elif count == 7:
                new_rating = 4
            elif count == 8:
                new_rating = 3
            elif count == 9:
                new_rating = 2
            else: # 10-12 boxes
                new_rating = 1

            # Convert disposables list to JSON string for storage
            disposables_json = json.dumps(disposables_checked)

            # 4. UPDATE DATABASE
            # Update the place's rating and disposables list
            db.execute(
                """
                UPDATE places
                SET plastic_rating = ?, disposables = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_rating, disposables_json, datetime.now(), place_id)
            )

            # Add the mandatory review
            db.execute(
                "INSERT INTO reviews (review, user_id, place_id) VALUES (?, ?, ?)",
                (review_text, session["user_id"], place_id)
            )

            db.commit()
            flash(f"'{place.name}' updated successfully!", "success")
            return redirect(url_for("place_page", place_id=place_id))

        else: # GET request (Display form)
            # Convert JSON string from DB back to Python list for template
            initial_disposables = json.loads(place["disposables"]) if place["disposables"] else []
            return render_template("edit_place.html", place=place, initial_disposables=initial_disposables)
    finally:
        db.close()

# Add place Page
@app.route("/add", methods=["GET", "POST"])
@login_required
def add():
    if request.method == "POST":
        # Get data
        place_name = request.form.get("place_name")
        location = request.form.get("location")
        review = request.form.get("review")
        disposables_checked = request.form.getlist("disposables")
        
        # Validate input
        if not place_name or not location:
            flash("Place name and location are required.", "danger")
            return redirect(url_for("add"))
            
        # Calculate plastic rating
        count = len(disposables_checked)
        if count <= 1:
            rating = 10
        elif count == 2:
            rating = 9
        elif count == 3:
            rating = 8
        elif count == 4:
            rating = 7
        elif count == 5:
            rating = 6
        elif count == 6:
            rating = 5
        elif count == 7:
            rating = 4
        elif count == 8:
            rating = 3
        elif count == 9:
            rating = 2
        else: # 10-12 boxes
            rating = 1
            
        # Insert into database
        user_id = session["user_id"]
        db = get_db_connection()
        try:
            # Insert the place and get its new ID
            disposables_json = json.dumps(disposables_checked)
            cursor = db.execute(
                "INSERT INTO places (name, location, user_id, plastic_rating, disposables) VALUES (?, ?, ?, ?, ?)",
                (place_name, location, user_id, rating, disposables_json)
            )
            place_id = cursor.lastrowid # Get the ID of the place just inserted

            # If a review was written, insert it into the reviews table
            if review:
                db.execute(
                    "INSERT INTO reviews (review, user_id, place_id) VALUES (?, ?, ?)",
                    (review, user_id, place_id)
                )
            
            db.commit()
            flash(f"{place_name} was successfully added!", "success")
            return redirect(url_for("index"))

        finally:
            db.close()

    else: 
        return render_template("add.html")

# About Page
@app.route("/about")
def about():
    return render_template("about.html")

# Login
@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":
        # Clear any existing user_id
        session.clear()

        # Get data from form
        email = request.form.get("email")
        password = request.form.get("password")

        # Server-side validation
        if not all([email, password]):
            flash("All fields must be filled out.", "danger")
            return redirect(url_for("login"))

        if not EMAIL_REGEX.match(email):
            flash("Invalid email address.", "danger")
            return redirect(url_for("login"))
        
        db = get_db_connection()
        try:
            # Query database for username
            user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

            # Ensure email exists and password is correct
            if not user or not check_password_hash(user["hash"], password):
                flash("Invalid email or password", "danger")
                return redirect(url_for("login"))

            # Remember which user has logged in
            session["user_id"] = user["id"]

            # Redirect user to home page
            flash("You were successfully logged in!", "success")
            return redirect(url_for("index"))
        
        finally:
            # Ensure the database connection is always closed
            db.close()
    else: 
        return render_template("login.html")

# Logout
@app.route("/logout")
def logout():
    # Clear the session to "log the user out"
    session.clear()
    return redirect(url_for("index"))

# Register
@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":
        # Get data
        name = request.form.get("name")
        age = request.form.get("age")
        city = request.form.get("city")
        email = request.form.get("email")
        password = request.form.get("password")
        confirmation = request.form.get("confirmation")
        is_owner = request.form.get("is_owner") == "true"

        # Server side validation
        # Check if all fields are filled
        if not all([name, age, city, email, password, confirmation]):
            flash("All fields must be filled out.", "danger")
            return redirect(url_for("register"))
        # Check for valid e-mail
        if not EMAIL_REGEX.match(email):
            flash("Invalid email address.", "danger")
            return redirect(url_for("register"))
        # Check for matching passwords
        if password != confirmation:
            flash("Passwords don't match.", "danger")
            return redirect(url_for("register"))
        
        # Check if e-mail already exists
        db = get_db_connection()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user:
            flash("Email address already registered.", "danger")
            db.close()
            return redirect(url_for("register"))
        
        # Hash password and insert user into the database
        hash = generate_password_hash(password)
        db.execute(
            "INSERT INTO users (name, age, city, email, hash, is_owner) VALUES (?, ?, ?, ?, ?, ?)",
            (name, age, city, email, hash, is_owner)
        )
        db.commit()
        db.close()

        flash("Registration successful! Please log in.", "success")
        return redirect(url_for("login")) # Redirect to login after successful registration

    return render_template("register.html")

# Make the app run directly from the command line
if __name__ == "__main__":
    app.run(debug=True)