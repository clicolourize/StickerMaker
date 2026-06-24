# Sticker Maker

A simple web-based tool for creating custom stickers from images or AI-generated content. Built with Python (Flask) and designed for easy use on both Linux and Windows.

---

## Features

- Upload images and convert them into stickers  
- AI image generation support  
- Crop and select image regions  
- Add custom captions/text to stickers  
- Export stickers optimized for:
  - WhatsApp  
  - Telegram  
  - Signal  

---

## How It Works

1. Start the application  
2. Open the web interface in your browser  
3. Upload an image or generate one using AI  
4. Crop/select the area you want  
5. Add captions if needed  
6. Export the sticker in the desired format  

---

## Installation

### Requirements
- Python 3.8+
- pip

Install dependencies:

```bash
pip install -r requirements.txt
Running the App
Linux
bash run.sh
Windows
run.bat
Project Structure
Sticker Maker/
├── ai_generator.py
├── sticker_maker.py
├── run.sh
├── run.bat
├── requirements.txt
├── templates/
│   └── index.html
├── stickers/
└── .gitignore
Output

All generated stickers are saved in the stickers/ folder.

License

MIT License

Copyright (c) 2026 clicolourize

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
