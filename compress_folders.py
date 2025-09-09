#!/usr/bin/env python3
"""
Script to compress all folders ending with .robot in the current directory into separate ZIP files.
Uploads ZIP files directly to a MinIO bucket without writing to disk.
Also writes the URLs to a database table.
"""

import os
import zipfile
import json
import io
import pymysql
from pathlib import Path
from minio import Minio
from minio.error import S3Error
import uuid
from datetime import datetime

def load_config(config_path="minio_config.json"):
    """
    Load configuration from JSON file.
    
    Args:
        config_path (str): Path to the configuration file
        
    Returns:
        dict: Configuration dictionary
    """
    with open(config_path, 'r') as f:
        return json.load(f)

def compress_folder_to_memory(folder_path):
    """
    Compress a folder to a ZIP file in memory.
    
    Args:
        folder_path (str): Path to the folder to compress
        
    Returns:
        io.BytesIO: In-memory ZIP file
    """
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(folder_path):
            for file in files:
                file_path = os.path.join(root, file)
                # Add file to zip with relative path
                arcname = os.path.relpath(file_path, folder_path)
                zipf.write(file_path, arcname=arcname)
    zip_buffer.seek(0)
    return zip_buffer

def get_robot_description(folder_path):
    """
    Read the description from description.txt file in the robot folder.
    
    Args:
        folder_path (str): Path to the robot folder
        
    Returns:
        str: Description content or default description
    """
    description_file = Path(folder_path) / "description.txt"
    if description_file.exists():
        try:
            with open(description_file, 'r', encoding='utf-8') as f:
                return f.read().strip()
        except Exception as e:
            print(f"Error reading description.txt: {e}")
            return "Robot model description"
    else:
        return "Robot model description"

def get_db_connection(config):
    """
    Create a database connection using DSN format.
    
    Args:
        config (dict): Database configuration
        
    Returns:
        connection: Database connection object
    """
    # Create DSN string
    dsn = "%s:%s@tcp(%s:%s)/%s?charset=utf8mb4&parseTime=True&loc=Local" % (
        config.get("db_user", "robot_user"),
        config.get("db_password", "robot_password"),
        config.get("db_host", "localhost"),
        config.get("db_port", 3306),
        config.get("db_name", "robot_db")
    )
    
    # Parse the DSN to extract connection parameters
    # Format: user:password@tcp(host:port)/database
    parts = dsn.split('@')
    user_pass = parts[0].split(':')
    user = user_pass[0]
    password = user_pass[1]
    
    tcp_part = parts[1].split('/')
    host_port = tcp_part[0].replace('tcp(', '').replace(')', '')
    host, port = host_port.split(':')
    
    database = tcp_part[1].split('?')[0]
    
    # Connect to the database
    return pymysql.connect(
        host=host,
        port=int(port),
        user=user,
        password=password,
        database=database,
        charset='utf8mb4'
    )

def write_to_database(name, description, resource_url, config):
    """
    Write robot model information to the database.
    
    Args:
        name (str): Name of the robot model (including .robot extension)
        description (str): Description of the robot model
        resource_url (str): URL to the robot model resource
        config (dict): Configuration dictionary
    """
    try:
        # Connect to the database
        conn = get_db_connection(config)
        cur = conn.cursor()
        
        # Check if a record with this name already exists
        cur.execute("SELECT id FROM robot_model WHERE name = %s", (name,))
        result = cur.fetchone()
        
        if result:
            # Update existing record
            robot_id = result[0]
            cur.execute("""
                UPDATE robot_model 
                SET description = %s, resource_url = %s, utime = %s
                WHERE id = %s
            """, (description, resource_url, int(datetime.now().timestamp()), robot_id))
            print(f"Updated existing record for '{name}' in database")
        else:
            # Insert new record
            robot_id = str(uuid.uuid4())
            cur.execute("""
                INSERT INTO robot_model (id, name, description, resource_url, ctime, utime)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (robot_id, name, description, resource_url, 
                  int(datetime.now().timestamp()), int(datetime.now().timestamp())))
            print(f"Inserted new record for '{name}' in database")
        
        # Commit changes and close connection
        conn.commit()
        cur.close()
        conn.close()
        
    except Exception as e:
        print(f"Error writing to database: {e}")

def upload_to_bucket(folder_items, config):
    """
    Compress folders in memory and upload ZIP files to a MinIO bucket.
    
    Args:
        folder_items (list): List of folder paths to compress and upload
        config (dict): Configuration dictionary
    """
    # Initialize MinIO client
    client = Minio(
        config["minio_endpoint"],
        access_key=config["minio_access_key"],
        secret_key=config["minio_secret_key"],
        secure=True  # Set to True for HTTPS
    )
    
    bucket_name = config["bucket_name"]
    path_prefix = config["path_prefix"]
    
    try:
        # Check if bucket exists, create if it doesn't
        if not client.bucket_exists(bucket_name):
            print(f"Bucket '{bucket_name}' does not exist. Creating...")
            client.make_bucket(bucket_name)
        else:
            print(f"Bucket '{bucket_name}' exists.")
            
        # Process each folder
        for folder in folder_items:
            folder_name = folder.name
            zip_filename = f"{folder_name}.zip"
            object_name = f"{path_prefix}/{zip_filename}"
            
            print(f"\nCompressing '{folder_name}' to '{zip_filename}' in memory...")
            try:
                # Compress folder to memory
                zip_buffer = compress_folder_to_memory(str(folder))
                print(f"Successfully created '{zip_filename}' in memory")
                
                # Upload the file (this will overwrite if it exists)
                print(f"Uploading '{zip_filename}' to '{bucket_name}/{object_name}'...")
                client.put_object(
                    bucket_name, 
                    object_name, 
                    zip_buffer, 
                    length=zip_buffer.getbuffer().nbytes,
                    content_type="application/zip"
                )
                print(f"Successfully uploaded '{zip_filename}'")
                
                # Generate resource URL
                resource_url = f"https://{config['minio_endpoint']}/{bucket_name}/{object_name}"
                
                # Use the full folder name (including .robot extension) as the robot name
                robot_name = folder_name  # Keep the .robot extension
                
                # Get description from description.txt file
                description = get_robot_description(str(folder))
                
                # Write to database
                write_to_database(robot_name, description, resource_url, config)
                
            except Exception as e:
                print(f"Error processing '{folder_name}': {e}")
            
    except Exception as e:
        print(f"Error uploading files: {e}")

def main():
    # Load configuration
    try:
        config = load_config()
        print("Configuration loaded successfully.")
    except Exception as e:
        print(f"Error loading configuration: {e}")
        return
    
    # Get current directory
    current_dir = Path.cwd()
    print(f"Working in directory: {current_dir}")
    
    # Get all items in current directory that end with .robot
    items = [item for item in current_dir.iterdir() if item.is_dir() and item.name.endswith('.robot')]
    
    if not items:
        print("No .robot folders found in the current directory.")
        return
    
    print(f"Found {len(items)} .robot folder(s) to compress:")
    for item in items:
        print(f"  - {item.name}")
    
    # Upload folders to bucket
    print(f"\nProcessing {len(items)} folder(s)...")
    upload_to_bucket(items, config)
    
    print("\nProcessing completed.")

if __name__ == "__main__":
    main()