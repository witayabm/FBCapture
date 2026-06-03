# Git Setup Guide

คู่มือนี้ใช้เป็น guideline สำหรับเริ่มโปรเจกต์ใหม่ด้วย `git` และเชื่อมกับ GitHub ให้เรียบร้อย

## เป้าหมาย

- สร้าง git repository ในโปรเจกต์
- ตั้งค่า remote ไปยัง GitHub
- ทำ commit แรก
- push ขึ้น GitHub
- กันไฟล์ที่ไม่ควรขึ้น repo ด้วย `.gitignore`

## ก่อนเริ่ม

ตรวจว่าเครื่องมี `git` ติดตั้งแล้ว:

```powershell
git --version
```

ถ้ายังไม่มี ให้ติดตั้ง Git ก่อน

## ขั้นตอนเริ่มโปรเจกต์ใหม่

### 1) เข้าโฟลเดอร์โปรเจกต์

```powershell
cd C:\path\to\your-project
```

### 2) สร้าง git repository

```powershell
git init
git branch -M main
```

### 3) ตั้งค่า `.gitignore`

แนะนำให้เพิ่มไฟล์/โฟลเดอร์ที่ไม่ควรถูก commit เช่น:

```gitignore
.env
.venv/
__pycache__/
output/
dist/
build/
*.log
```

ถ้าโปรเจกต์มีไฟล์เฉพาะทางอื่น ๆ เช่น cache, temp, model, dataset หรือไฟล์ export ขนาดใหญ่ ให้เพิ่มเข้า `.gitignore` ด้วย

### 4) ตรวจสถานะไฟล์

```powershell
git status
```

### 5) เพิ่มไฟล์และ commit แรก

```powershell
git add .
git commit -m "Initial commit"
```

### 6) สร้าง repository บน GitHub

สร้าง repo ใหม่บน GitHub เช่น:

- `https://github.com/<username>/<repo-name>.git`

ถ้า GitHub สร้าง README หรือ `.gitignore` มาแล้วตั้งแต่ต้น อาจต้องระวังเรื่อง commit ชนกันตอน push

### 7) ผูก remote origin

```powershell
git remote add origin https://github.com/<username>/<repo-name>.git
```

ตรวจสอบได้ด้วย:

```powershell
git remote -v
```

### 8) push ขึ้น GitHub

```powershell
git push -u origin main
```

## กรณี repo บน GitHub มีข้อมูลอยู่แล้ว

ถ้า repository บน GitHub ไม่ใช่ repo ว่าง และมี commit อยู่ก่อนแล้ว ให้ดึงมาก่อน:

```powershell
git pull --rebase origin main
git push -u origin main
```

ถ้า branch หลักบน GitHub ใช้ชื่อ `master` แทน `main` ให้เปลี่ยนชื่อ branch ให้ตรงกัน

## คำสั่งที่ใช้บ่อย

```powershell
git status
git add .
git commit -m "message"
git push
git pull --rebase
git branch
git remote -v
```

## แนวทางที่แนะนำสำหรับโปรเจกต์ถัดไป

- เพิ่ม `.gitignore` ตั้งแต่ต้น
- อย่า commit `.env`, `.venv/`, cache, หรือ output ที่สร้างขึ้นอัตโนมัติ
- ทำ commit เล็ก ๆ แต่สม่ำเสมอ
- ตั้งชื่อ commit ให้สื่อความหมาย เช่น `Initial commit`, `Add OCR pipeline`, `Fix capture scroll logic`
- ถ้าโปรเจกต์มีไฟล์ใหญ่หรือข้อมูลส่วนตัว ให้แยกออกจาก repo ตั้งแต่ต้น

## Template สั้น ๆ

```powershell
cd C:\path\to\project
git init
git branch -M main
git add .
git commit -m "Initial commit"
git remote add origin https://github.com/<username>/<repo-name>.git
git push -u origin main
```

