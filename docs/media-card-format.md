# Media card format (what the Media Adder writes, what the console's media hub reads)

Console screen 640x480. The media card goes in the console's second card slot and is read-only on the console;
everything is prepared on the PC by the Media tab of the Console Game and Media Adder.

## Card layout
```
<media card root>\
  Music\<Language>\<Genre>\<Album or Artist>\<songs>   + cover.jpg per album folder, optional *.lrc beside songs
  Music\Playlists\*.m3u                    playlists made on the PC (relative paths)
  Videos\<Folder>\<video>.mp4              + <video>.jpg poster, optional <video>.txt description
  Videos\<Series>\Season N\SxxEyy - Title.mp4   series (anime): + series.json, cover.jpg (key art)
  Books\Books\<Title>\                      page pictures + cover.jpg, book.json (see Books)
  Books\Manga\<Series>\Volume NN\           (or Chapter NNNN) ; cover.jpg, book.json in <Series>\
  Books\Manhwa\<Series>\Chapter NNNN\       ; cover.jpg, book.json in <Series>\
  Books\<Title>.epub / .txt                 text books, read as text (reflowed)
  READ-ME-MEDIA-CARD.txt
```
Backgrounds do not go on the media card: they go to the GAMES card `frogui\wallpapers\` (the menu's Wallpaper
setting reads that folder), as 640x480 JPG/PNG.

## Video
- MP4, H.264 (Main or Baseline, level 3.0), yuv420p, AAC-LC stereo 64 kbps, 44.1 or 48 kHz.
- Widescreen: 640x360 (fits the width, thin bars). 4:3: 640x480. Never upscale.
- Video bitrate about 500 kbps (about 85 MB per 24-minute episode). Keyframe at least every 2 s (smooth skipping).
- Subtitles: burned into the picture when the source has them (the console player may not read subtitle files);
  choose the language (default English) when there are several tracks.
- Poster: `<video>.jpg`, 320x180, a frame from about 10% in, unless the user picks one.
- Description: `<video>.txt` (plain text, one paragraph), optional.
- Series: folder per series, `Season N` subfolders, files named `SxxEyy - Title.mp4` (numbers from the source
  file names: S01E05, "- 05", "Episode 5", "E05"). `series.json`:
  ```json
  {"title": "...", "kind": "series", "complete": true, "language": "Japanese", "subtitles": "English",
   "intro": {"start": 0, "length": 90}, "cover": "cover.jpg"}
  ```
  `intro` is optional (seconds); used by "Skip intro". Chapters named "Opening"/"OP"/"Intro" in the source can fill it.

## Music
- Keep MP3, FLAC, OGG, OPUS, WAV, M4A/AAC as they are (the console reads the tags). Convert anything else
  (WMA, ALAC in M4A if unsupported, APE...) to MP3 192 kbps, keeping the tags (title, artist, album, genre, year,
  track number).
- `cover.jpg` in each album folder, 300x300, taken from the embedded picture when there is one.
- Sorted into folders `Music\<Language>\<Genre>\<Album>\`. Language: the `language` tag, else the letters of
  the title/artist/album (Tamil, Devanagari, Hangul, kana...), else a language word in the source folder names
  ("Tamil songs", "Bollywood"), else "Other". Genre: the first `genre` tag, else a genre word in the folder names,
  else "Other". Both can be changed on the PC (several songs at once).
- The chosen language and genre are also written into the song's own tags (`language`, `genre`; stream copy, no
  quality loss), so the folders and the tags agree. M4A, AAC and WAV get the genre only (no standard language tag);
  "Other" and "Instrumental" are never written as a language. Read the folder for the language, the tags for the rest.

## Photos (screenshots are made on the console; only backgrounds are added)
- Backgrounds: 640x480 exactly (fill and centre-crop, or letterbox when the user chooses "fit"), JPG quality 90,
  written to the games card `frogui\wallpapers\`.

## Books
For the console's sideways reader (the console held sideways: 480 wide x 640 tall). Prepared on the PC as page pictures, so the console only shows images (fast, works for any PDF and any
script, including Tamil). Every book picture is 480 wide.
- **book** (novels and picture books from PDF): each page rendered at width 1280, white margins trimmed, then
  resized to width 480, height as it comes; PNG 8-bit grey when the page has no colour, else JPG quality 85.
- **manga**: each page at width 480, height as it comes (about 680); greyscale PNG, or JPG 85 if colour;
  `direction` "rtl" by default (the user can switch to "ltr"). Double-page spreads (width > height) split into two
  pages in reading order.
- **manhwa / webtoon**: the chapter's long strip at width 480, cut into pieces about 1200 px tall at the white
  gaps between panels where possible (a plain cut if no gap is within 200 px), no overlap; JPG quality 85.
- Folders: `Books\Manhwa\<Series>\Chapter 0012\` (`0012.5`, `0000.1`, `0000`),
  `Books\Manga\<Series>\Volume 02\` (or `Chapter NNNN` when the name is by chapter),
  `Books\Books\<Title>\`. Names keep letters of any script, digits, spaces, `-`, `.` and `'`.
- Pages and pieces: `0001`, `0002`... in reading order. One page or piece is at most 1600 px tall and about
  400 KB (a JPG is saved at a lower quality, down to 60, to fit). At most 999 in one folder.
- `cover.jpg`: 200x280 from the first page, in the series folder (manga, manhwa) or the book folder.
- `book.json`, one per series or book (`chapters` = chapter or volume folders in the series; 1 for a book):
  ```json
  {"title": "...", "author": "...", "kind": "book|manga|manhwa", "direction": "ltr|rtl",
   "width": 480, "chapters": 24, "source": "Page Printer"}
  ```
  `source` is "Page Printer" for its files (`<Series> - Chapter <number>.pdf`), else the PDF's file name.
- EPUB and TXT: copied as they are (the console reflows the text).

## Limits
- Free tools only: FFmpeg and pypdfium2, which the user installs themselves.
- Nothing is fetched from the internet for media content: the tool only converts the user's own files.
- Check free space before copying; read back every copied file (as the Game Adder does).
