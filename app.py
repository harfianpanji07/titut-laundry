"""Putra Laundry - Sistem Informasi Manajemen Laundry (Flask)."""
import math
from datetime import datetime
from functools import wraps

from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash

from db import close_db, execute, query_all, query_one

app = Flask(__name__)
app.config.from_object("config")
app.teardown_appcontext(close_db)


# ---------------------------------------------------------------- util
@app.template_filter("rupiah")
def rupiah(value):
    """Format angka menjadi string mata uang Rupiah."""
    try:
        return f"Rp {float(value or 0):,.0f}".replace(",", ".")
    except (TypeError, ValueError):
        return "Rp 0"


def login_required(view):
    """Decorator memastikan pengguna sudah login."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def owner_required(view):
    """Decorator membatasi akses khusus role owner."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "owner":
            abort(403)
        return view(*args, **kwargs)
    return login_required(wrapped)


def pegawai_required(view):
    """Decorator membatasi akses khusus role pegawai."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "pegawai":
            abort(403)
        return view(*args, **kwargs)
    return login_required(wrapped)


# ---------------------------------------------------------------- auth (US-01)
@app.route("/login", methods=["GET", "POST"])
def login():
    """Menampilkan halaman login dan memproses autentikasi pengguna."""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = query_one(
            "SELECT id, nama, username, password_hash, role "
            "FROM users WHERE username = %s AND aktif = 1", (username,))
        try:
            ok = bool(user) and check_password_hash(user["password_hash"], password)
        except ValueError:
            ok = False
        if ok:
            session.clear()
            session["user_id"] = user["id"]
            session["nama"] = user["nama"]
            session["role"] = user["role"]
            return redirect(url_for("dashboard"))
        flash("Username atau password salah.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    """Menghapus sesi pengguna dan mengarahkan ke halaman login."""
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- dashboard (US-13, US-10)
@app.route("/")
@login_required
def dashboard():
    """Menampilkan ringkasan dashboard, antrian pekerjaan, dan pengingat selesai."""
    ringkasan = query_one("SELECT * FROM v_dashboard") if session["role"] == "owner" else None
    antrian = query_all("SELECT * FROM v_antrian_pekerjaan LIMIT 20")
    reminder = query_all("SELECT * FROM v_reminder_selesai ORDER BY tanggal_selesai")
    return render_template("dashboard.html", ringkasan=ringkasan,
                           antrian=antrian, reminder=reminder)


# ---------------------------------------------------------------- pelanggan (US-02)
@app.route("/pelanggan")
@login_required
def pelanggan_list():
    """Menampilkan daftar pelanggan dengan pencarian nama atau nomor WhatsApp."""
    q = request.args.get("q", "").strip()
    rows = query_all(
        "SELECT id, nama, no_whatsapp, alamat, is_member FROM pelanggan "
        "WHERE nama LIKE %s OR no_whatsapp LIKE %s ORDER BY nama LIMIT 100",
        (f"%{q}%", f"%{q}%"))
    return render_template("pelanggan_list.html", rows=rows, q=q)


@app.route("/pelanggan/tambah", methods=["GET", "POST"])
@login_required
def pelanggan_tambah():
    """Menambahkan data pelanggan baru ke database."""
    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        wa = request.form.get("no_whatsapp", "").strip()
        if not nama or not wa:
            flash("Nama dan nomor WhatsApp wajib diisi.", "danger")
        else:
            execute(
                "INSERT INTO pelanggan (nama, no_whatsapp, alamat, is_member) "
                "VALUES (%s, %s, %s, %s)",
                (nama, wa, request.form.get("alamat", "").strip() or None,
                 1 if request.form.get("is_member") else 0))
            flash("Pelanggan berhasil ditambahkan.", "success")
            return redirect(url_for("pelanggan_list"))
    return render_template("pelanggan_form.html", p=None)


@app.route("/pelanggan/<int:pid>/ubah", methods=["GET", "POST"])
@login_required
def pelanggan_ubah(pid):
    """Memperbarui data pelanggan berdasarkan ID."""
    p = query_one("SELECT * FROM pelanggan WHERE id = %s", (pid,))
    if not p:
        abort(404)
    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        wa = request.form.get("no_whatsapp", "").strip()
        if not nama or not wa:
            flash("Nama dan nomor WhatsApp wajib diisi.", "danger")
        else:
            execute(
                "UPDATE pelanggan SET nama=%s, no_whatsapp=%s, alamat=%s, is_member=%s "
                "WHERE id=%s",
                (nama, wa, request.form.get("alamat", "").strip() or None,
                 1 if request.form.get("is_member") else 0, pid))
            flash("Data pelanggan diperbarui.", "success")
            return redirect(url_for("pelanggan_list"))
    return render_template("pelanggan_form.html", p=p)


# ---------------------------------------------------------------- layanan & tarif (US-03)
@app.route("/layanan")
@login_required
def layanan_list():
    """Menampilkan daftar seluruh layanan dan tarif per kilogram."""
    rows = query_all("SELECT * FROM layanan ORDER BY nama_layanan")
    return render_template("layanan_list.html", rows=rows)


@app.route("/layanan/tambah", methods=["GET", "POST"])
@pegawai_required
def layanan_tambah():
    """Menambahkan jenis layanan laundry baru (khusus pegawai)."""
    if request.method == "POST":
        try:
            nama = request.form["nama_layanan"].strip()
            tarif = float(request.form["tarif_per_kg"])
            jam = int(request.form["estimasi_jam"])
            if not nama or not math.isfinite(tarif) or tarif < 0 or jam < 0:
                raise ValueError
        except (KeyError, ValueError):
            flash("Isi nama, tarif, dan estimasi jam dengan benar.", "danger")
        else:
            execute("INSERT INTO layanan (nama_layanan, tarif_per_kg, estimasi_jam) "
                    "VALUES (%s, %s, %s)", (nama, tarif, jam))
            flash("Layanan ditambahkan.", "success")
            return redirect(url_for("layanan_list"))
    return render_template("layanan_form.html", l=None)


@app.route("/layanan/<int:lid>/ubah", methods=["GET", "POST"])
@pegawai_required
def layanan_ubah(lid):
    """Memperbarui tarif, estimasi jam, dan status layanan (khusus pegawai)."""
    l = query_one("SELECT * FROM layanan WHERE id = %s", (lid,))
    if not l:
        abort(404)
    if request.method == "POST":
        try:
            nama = request.form["nama_layanan"].strip()
            tarif = float(request.form["tarif_per_kg"])
            jam = int(request.form["estimasi_jam"])
            if not nama or not math.isfinite(tarif) or tarif < 0 or jam < 0:
                raise ValueError
        except (KeyError, ValueError):
            flash("Isi nama, tarif, dan estimasi jam dengan benar.", "danger")
        else:
            execute("UPDATE layanan SET nama_layanan=%s, tarif_per_kg=%s, estimasi_jam=%s, "
                    "aktif=%s WHERE id=%s",
                    (nama, tarif, jam, 1 if request.form.get("aktif") else 0, lid))
            flash("Layanan diperbarui.", "success")
            return redirect(url_for("layanan_list"))
    return render_template("layanan_form.html", l=l)


# ---------------------------------------------------------------- transaksi & nota (Sprint 2)
def _parse_transaksi_items(layanan_ids, qtys):
    """Memvalidasi rincian layanan dan menghitung total berat serta total biaya."""
    items_valid = []
    total_biaya = 0.0
    total_berat = 0.0
    for lid, qty_str in zip(layanan_ids, qtys):
        if not lid:
            continue
        layanan = query_one("SELECT id, tarif_per_kg FROM layanan WHERE id = %s", (lid,))
        berat_val = float(qty_str or 0)
        if layanan and berat_val > 0:
            tarif = float(layanan["tarif_per_kg"])
            subtotal = tarif * berat_val
            total_biaya += subtotal
            total_berat += berat_val
            items_valid.append((layanan["id"], berat_val, tarif, subtotal))
    return items_valid, total_berat, total_biaya


def _resolve_pelanggan_id(form):
    """Mengambil ID pelanggan lama atau langsung mendaftarkan pelanggan baru dari form."""
    mode = form.get("mode_pelanggan", "lama")
    if mode == "baru":
        nama = form.get("pelanggan_nama_baru", "").strip()
        wa = form.get("pelanggan_wa_baru", "").strip()
        alamat = form.get("pelanggan_alamat_baru", "").strip() or None
        is_member = 1 if form.get("pelanggan_member_baru") else 0
        if not nama or not wa:
            return None
        execute(
            "INSERT INTO pelanggan (nama, no_whatsapp, alamat, is_member) "
            "VALUES (%s, %s, %s, %s)",
            (nama, wa, alamat, is_member)
        )
        row = query_one(
            "SELECT id FROM pelanggan WHERE nama = %s AND no_whatsapp = %s "
            "ORDER BY id DESC LIMIT 1",
            (nama, wa)
        )
        return row["id"] if row else None
    return form.get("pelanggan_id") or None


def _simpan_transaksi(header_data, items_valid):
    """Menyimpan header dan detail transaksi ke database lalu mengembalikan ID transaksi."""
    no_trx = "TRX-" + datetime.now().strftime("%y%m%d%H%M%S")
    execute(
        "INSERT INTO transaksi (no_transaksi, pelanggan_id, user_id, "
        "estimasi_selesai, total_berat, total_biaya, status_pembayaran, "
        "metode_pembayaran, status_pengambilan, keterangan) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (no_trx, *header_data)
    )
    trx = query_one("SELECT id FROM transaksi WHERE no_transaksi = %s", (no_trx,))
    for lid, berat_val, tarif, subtotal in items_valid:
        execute(
            "INSERT INTO detail_transaksi (transaksi_id, layanan_id, berat_kg, "
            "tarif_per_kg, subtotal) VALUES (%s, %s, %s, %s, %s)",
            (trx["id"], lid, berat_val, tarif, subtotal)
        )
    return trx["id"]


@app.route("/transaksi/baru", methods=["GET", "POST"])
@pegawai_required
def transaksi_baru():
    """Menampilkan form transaksi baru dan menyimpan pesanan cucian."""
    if request.method == "POST":
        pelanggan_id = _resolve_pelanggan_id(request.form)
        layanan_ids = request.form.getlist("layanan_id[]")
        qtys = request.form.getlist("qty[]")
        if not pelanggan_id or not layanan_ids:
            flash("Lengkapi data pelanggan dan pilih minimal satu layanan.", "danger")
        else:
            items_valid, total_berat, total_biaya = _parse_transaksi_items(layanan_ids, qtys)
            if not items_valid:
                flash("Layanan atau berat cucian tidak valid.", "danger")
            else:
                metode = request.form.get("metode_pembayaran", "Belum Lunas")
                status_bayar = "Belum Lunas" if metode == "Belum Lunas" else request.form.get(
                    "status_bayar", "Lunas"
                )
                header = (
                    pelanggan_id,
                    session["user_id"],
                    request.form.get("estimasi_selesai") or None,
                    total_berat,
                    total_biaya,
                    status_bayar,
                    metode,
                    "Belum Diambil",
                    request.form.get("catatan", "").strip() or None,
                )
                tid = _simpan_transaksi(header, items_valid)
                flash("Transaksi berhasil disimpan!", "success")
                return redirect(url_for("nota_transaksi", tid=tid))

    pelanggan = query_all("SELECT id, nama, no_whatsapp, alamat FROM pelanggan ORDER BY nama")
    layanan = query_all(
        "SELECT id, nama_layanan, tarif_per_kg FROM layanan WHERE aktif = 1 ORDER BY nama_layanan"
    )
    return render_template("transaksi_baru.html", pelanggan_list=pelanggan, layanan_list=layanan)


@app.route("/transaksi/<int:tid>/nota")
@login_required
def nota_transaksi(tid):
    """Menampilkan halaman nota cetak dan ringkasan kirim WhatsApp."""
    trx = query_one("""
        SELECT t.*,
               t.no_transaksi AS kode_transaksi,
               t.total_biaya AS total_harga,
               t.status_pembayaran AS status_bayar,
               t.keterangan AS catatan,
               p.nama AS nama_pelanggan,
               p.no_whatsapp AS no_hp,
               u.nama AS nama_kasir
        FROM transaksi t
        JOIN pelanggan p ON t.pelanggan_id = p.id
        LEFT JOIN users u ON t.user_id = u.id
        WHERE t.id = %s
    """, (tid,))
    if not trx:
        abort(404)

    items = query_all("""
        SELECT dt.*,
               dt.berat_kg AS qty,
               dt.tarif_per_kg AS harga_satuan,
               l.nama_layanan,
               'kg' AS satuan
        FROM detail_transaksi dt
        JOIN layanan l ON dt.layanan_id = l.id
        WHERE dt.transaksi_id = %s
    """, (tid,))
    return render_template("nota.html", transaksi=trx, detail_items=items)


@app.route("/transaksi/<int:tid>/bayar", methods=["POST"])
@login_required
def transaksi_update_bayar(tid):
    """Memperbarui status pembayaran transaksi menjadi Lunas atau Belum Lunas."""
    trx = query_one(
        "SELECT id, status_pembayaran FROM transaksi WHERE id = %s",
        (tid,)
    )
    if not trx:
        abort(404)

    status_baru = request.form.get("status_pembayaran")
    if status_baru not in ("Lunas", "Belum Lunas"):
        status_baru = "Lunas" if trx["status_pembayaran"] != "Lunas" else "Belum Lunas"

    execute(
        "UPDATE transaksi SET status_pembayaran = %s WHERE id = %s",
        (status_baru, tid)
    )
    flash(f"Status pembayaran diperbarui menjadi {status_baru}.", "success")
    return redirect(url_for("nota_transaksi", tid=tid))


@app.route("/transaksi/<int:tid>/ambil", methods=["POST"])
@login_required
def transaksi_update_ambil(tid):
    """Memperbarui status pengambilan cucian menjadi Diambil atau Belum Diambil."""
    trx = query_one(
        "SELECT id, status_pengambilan FROM transaksi WHERE id = %s",
        (tid,)
    )
    if not trx:
        abort(404)

    status_baru = request.form.get("status_pengambilan")
    if status_baru not in ("Diambil", "Belum Diambil"):
        status_baru = "Diambil" if trx["status_pengambilan"] != "Diambil" else "Belum Diambil"

    execute(
        "UPDATE transaksi SET status_pengambilan = %s WHERE id = %s",
        (status_baru, tid)
    )
    flash(f"Status pengambilan diperbarui menjadi {status_baru}.", "success")
    return redirect(url_for("nota_transaksi", tid=tid))


@app.errorhandler(403)
def forbidden(_err):
    """Menampilkan halaman error 403 ketika akses ditolak."""
    return render_template("error.html", kode=403,
                           pesan="Anda tidak memiliki akses ke halaman ini."), 403


@app.errorhandler(404)
def not_found(_err):
    """Menampilkan halaman error 404 ketika halaman tidak ditemukan."""
    return render_template("error.html", kode=404, pesan="Halaman tidak ditemukan."), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)