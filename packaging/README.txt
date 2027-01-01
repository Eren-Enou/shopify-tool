SUPPLIER CATALOG INTELLIGENCE @VERSION@
Release candidate for evaluation

START
1. Extract the whole ZIP file to a folder of your choice, such as Documents. Do not start the
   application from inside the ZIP.
2. Open CatalogIntel.exe. Python or other software is not needed. For 64-bit Windows 11. It
   should also run on Windows 10, but that has not been tested yet.
3. Choose "Try it with made-up products" for a tour, or read "User guide\user-guide.html".

IF WINDOWS SHOWS A WARNING
This release is not digitally signed. Windows may therefore show "Windows protected your PC" and name
an unknown publisher. The warning means that Windows does not know the file, not that it found
something. Only continue if you got the ZIP from the seller directly and its checksum matches the
one you were given. In PowerShell:

    Get-FileHash @ZIP@

To continue: More info > Run anyway. If you are unsure, do not run it and ask the seller. Your
company or antivirus software may also block programs that are not signed. On Windows 11 with Smart App
Control turned on, it may be blocked with no way to continue. Do not turn that protection off for it.

YOUR DATA
Your history is not in this folder. It is in %LOCALAPPDATA%\CatalogIntel, on this computer only.

TO UPDATE
Make a backup (File > Back up all history). Close the application, extract the new version to a new
folder and use that one. Your history is found automatically, and a copy is kept if a new version
changes its format. The old folder can then be deleted.

TO REMOVE
Delete this folder. To delete your history as well, delete %LOCALAPPDATA%\CatalogIntel.

The application works offline and sends nothing anywhere. Third-party licenses are in "Licenses".
