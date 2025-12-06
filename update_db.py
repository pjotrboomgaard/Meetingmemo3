
import sqlite3
from flask import Flask
from app import app, db

# Run this in the Flask app context to ensure proper connection to the database
with app.app_context():
    # Execute the SQL command to add the columns
    try:
        # First check if audio_path exists
        db.session.execute("ALTER TABLE session ADD COLUMN audio_path VARCHAR(255)")
        print("Successfully added audio_path column to session table")
    except Exception as e:
        if "duplicate column name" in str(e).lower():
            print("Column audio_path already exists, no changes needed")
        else:
            print(f"Error adding audio_path column: {str(e)}")
    
    # Now add full_audio_path column
    try:
        db.session.execute("ALTER TABLE session ADD COLUMN full_audio_path VARCHAR(255)")
        db.session.commit()
        print("Successfully added full_audio_path column to session table")
    except Exception as e:
        if "duplicate column name" in str(e).lower():
            print("Column full_audio_path already exists, no changes needed")
        else:
            print(f"Error adding full_audio_path column: {str(e)}")
