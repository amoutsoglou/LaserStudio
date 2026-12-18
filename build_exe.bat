@echo off
cd /d "%~dp0"
"C:\Users\Error 6110\AppData\Local\Python\pythoncore-3.15-64\python.exe" -m PyInstaller ^
  --onefile --windowed --name LaserStudio ^
  --add-data "lang;lang" ^
  --add-data "ls_extras.py;." ^
  --add-data "ls_i18n.py;." ^
  --add-data "ls_machines.py;." ^
  --add-data "ls_theme.py;." ^
  --hidden-import=serial ^
  --hidden-import=serial.tools.list_ports ^
  --hidden-import=numpy ^
  --hidden-import=PIL ^
  --hidden-import=PIL.Image ^
  --hidden-import=PIL.ImageOps ^
  --hidden-import=PIL.ImageTk ^
  --hidden-import=cv2 ^
  --hidden-import=shapely ^
  --hidden-import=shapely.ops ^
  --hidden-import=shapely.geometry ^
  --hidden-import=skimage ^
  --hidden-import=skimage.morphology ^
  --hidden-import=skimage.filters ^
  --hidden-import=matplotlib ^
  --hidden-import=matplotlib.font_manager ^
  --hidden-import=ezdxf ^
  --hidden-import=potrace ^
  --hidden-import=sv_ttk ^
  --hidden-import=ls_extras ^
  --hidden-import=ls_i18n ^
  --hidden-import=ls_machines ^
  --hidden-import=ls_theme ^
  laser_studio.py
pause
