#!/usr/bin/env python3
"""
Script to compress all folders ending with .robot in the current directory into separate ZIP files.
Outputs ZIP files to a 'zip_files' directory and uploads them to a MinIO bucket.
"""

import os
import zipfile
import json
from pathlib import Path
from minio import Minio
from minio.error import S3Error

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

def compress_folder_to_zip(folder_path, zip_path):
    """
    Compress a folder to a ZIP file.
    
    Args:
        folder_path (str): Path to the folder to compress
        zip_path (str): Path where the ZIP file should be created
    """
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(folder_path):
            for file in files:
                file_path = os.path.join(root, file)
                # Add file to zip with relative path
                arcname = os.path.relpath(file_path, folder_path)
                zipf.write(file_path, arcname=arcname)

def upload_to_bucket(zip_files, config):
    """
    Upload ZIP files to a MinIO bucket.
    
    Args:
        zip_files (list): List of ZIP file paths to upload
        config (dict): Configuration dictionary
    """
    # Initialize MinIO client
    client = Minio(
        config["minio_endpoint"],
        access_key=config["minio_access_key"],
        secret_key=config["minio_secret_key"],
        secure=True  # Set to True if using HTTPS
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
            
        # Upload each ZIP file
        for zip_file in zip_files:
            file_name = os.path.basename(zip_file)
            object_name = f"{path_prefix}/{file_name}"
            
            # Check if object already exists
            try:
                client.stat_object(bucket_name, object_name)
                print(f"Object '{object_name}' already exists in bucket. Skipping...")
                continue
            except S3Error as e:
                if e.code != "NoSuchKey":
                    print(f"Error checking object existence: {e}")
                    continue
            
            # Upload the file
            print(f"Uploading '{file_name}' to '{bucket_name}/{object_name}'...")
            client.fput_object(bucket_name, object_name, zip_file)
            print(f"Successfully uploaded '{file_name}'")
            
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
    
    # Create zip_files directory if it doesn't exist
    zip_dir = current_dir / "zip_files"
    zip_dir.mkdir(exist_ok=True)
    print(f"ZIP files will be saved to: {zip_dir}")
    
    # Get all items in current directory that end with .robot
    items = [item for item in current_dir.iterdir() if item.is_dir() and item.name.endswith('.robot')]
    
    if not items:
        print("No .robot folders found in the current directory.")
        return
    
    print(f"Found {len(items)} .robot folder(s) to compress:")
    for item in items:
        print(f"  - {item.name}")
    
    # Compress each folder
    zip_files = []
    for folder in items:
        if folder.name.endswith('.zip'):
            # Skip existing zip files
            continue
            
        zip_filename = f"{folder.name}.zip"
        zip_path = zip_dir / zip_filename
        
        print(f"\nCompressing '{folder.name}' to '{zip_filename}'...")
        try:
            compress_folder_to_zip(str(folder), str(zip_path))
            print(f"Successfully created '{zip_filename}'")
            zip_files.append(str(zip_path))
        except Exception as e:
            print(f"Error compressing '{folder.name}': {e}")
    
    print("\nCompression process completed.")
    
    # Upload ZIP files to bucket
    if zip_files:
        print(f"\nUploading {len(zip_files)} ZIP file(s) to bucket...")
        upload_to_bucket(zip_files, config)
    else:
        print("No ZIP files to upload.")

if __name__ == "__main__":
    main()