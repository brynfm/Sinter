# Making a stand-in of a private workbook

Your real workbook stays on your computer. The stand-in maker is a page that runs in your browser, offline. It reads
your workbook and makes `stand-in.xlsx`: the same sheets and columns, filled with made-up values. Claude builds what you
asked for on the stand-in, and you put your real data in afterwards, on your own computer.

Never upload your real file.

1. Download `stand-in-maker.html` and save it on your computer.
2. Open the saved copy from your computer, in Edge or Chrome. The page cannot read files when opened from a website.
3. Pick your workbook (.xlsx or .xlsm). The page reads it there and then; nothing leaves your computer.
4. Check the confirm screen ("Claude will be able to read these"). Ticked sheet and column names go into the
   stand-in exactly as they are, so untick any name that gives something away. Tick "Hide more" to give every sheet and
   column a plain name and every sheet the same number of rows.
5. Click "Make the stand-in", then "Download stand-in.xlsx".
6. Open `stand-in.xlsx` in Excel and read its first sheet, `_about`. It says every value in the workbook is made up.
7. Look it over, sheet by sheet and column by column. If anything still looks real, go back and untick it.
8. Upload `stand-in.xlsx` to Claude, and only that file.

When Claude hands back the finished workbook or deck, it tells you how to put your real data in on your computer.
Never upload a workbook you have typed or pasted real data into, and never send figures or screenshots from your real
file. If something goes wrong, describe it in words and column names. If you use Claude on your computer, keep your
real file outside every folder you have given Claude.

If you upload the real file by mistake, it has already reached the server. Delete that chat and start again with the
stand-in.
