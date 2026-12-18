@echo off
cd /d "%~dp0"
python -m pip install --quiet pyserial pillow numpy matplotlib opencv-python shapely svgelements ezdxf scikit-image potracer sv-ttk
start "" pythonw laser_studio.py
