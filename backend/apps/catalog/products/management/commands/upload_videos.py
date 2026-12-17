"""Sube los videos del sitio (story-grid) a Cloudflare R2.

Fuente por defecto: /Recursos/videos
Destino en R2:      videos/<nombre-normalizado>.<ext>

Los nombres con prefijo numérico se normalizan (``9-akita-inu.mp4`` ->
``videos/akita-inu.mp4``) para que el frontend los referencie por raza.

Uso:
    python manage.py upload_videos --dry-run
    python manage.py upload_videos
    python manage.py upload_videos --force
"""

import hashlib
import mimetypes
import os
import re
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

DEFAULT_SOURCE_DIR = "/Recursos/videos"
DEFAULT_PREFIX = "videos"
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov"}


def _normalize_video_name(filename: str) -> str:
    stem, ext = os.path.splitext(filename)
    stem = re.sub(r"^\d+-", "", stem)
    return f"{stem.lower()}{ext.lower()}"


def _md5_file(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Command(BaseCommand):
    help = (
        "Sube los videos de /Recursos/videos a R2 bajo el prefijo videos/ "
        "y muestra la URL pública de cada uno para referenciarlos en el frontend."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dir",
            default=DEFAULT_SOURCE_DIR,
            help=f"Carpeta local de videos (default: {DEFAULT_SOURCE_DIR})",
        )
        parser.add_argument(
            "--prefix",
            default=DEFAULT_PREFIX,
            help=f"Prefijo en R2 (default: {DEFAULT_PREFIX})",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Mostrar el plan sin subir archivos.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Volver a subir aunque el archivo en R2 ya coincida.",
        )

    def _remote_matches(self, key: str, local_md5: str, local_size: int) -> bool:
        try:
            client = default_storage.connection.meta.client
            from django.conf import settings

            head = client.head_object(
                Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                Key=key,
            )
        except Exception:
            return False
        etag = (head.get("ETag") or "").strip('"')
        return (
            head.get("ContentLength") == local_size
            and etag.lower() == local_md5.lower()
        )

    def handle(self, *args, **options):
        source_dir = Path(options["dir"])
        if not source_dir.is_dir():
            raise CommandError(f"No existe el directorio de videos: {source_dir}")

        prefix = (options["prefix"] or "").strip("/")
        dry_run = options["dry_run"]
        force = options["force"]

        files = sorted(
            path
            for path in source_dir.iterdir()
            if path.is_file()
            and not path.name.startswith(".")
            and path.suffix.lower() in VIDEO_EXTENSIONS
        )
        if not files:
            raise CommandError(f"No se encontraron videos en {source_dir}")

        uploaded = 0
        skipped = 0
        errors = 0

        for path in files:
            filename = _normalize_video_name(path.name)
            key = f"{prefix}/{filename}" if prefix else filename
            url = default_storage.url(key)
            size = path.stat().st_size
            local_md5 = _md5_file(path)

            if not force and self._remote_matches(key, local_md5, size):
                skipped += 1
                self.stdout.write(f"[SKIP] {path.name} -> {key} (ya actualizado)")
                self.stdout.write(f"       {url}")
                continue

            self.stdout.write(f"[UPLOAD] {path.name} -> {key}")
            self.stdout.write(f"       {url}")

            if dry_run:
                uploaded += 1
                continue

            try:
                data = path.read_bytes()
                content_type = (
                    mimetypes.guess_type(filename)[0] or "video/mp4"
                )
                content = ContentFile(data)
                content.content_type = content_type
                if default_storage.exists(key):
                    default_storage.delete(key)
                saved_name = default_storage.save(key, content)
                if saved_name != key:
                    raise CommandError(
                        f"Se guardó con nombre inesperado: {saved_name} (esperado {key})"
                    )
                uploaded += 1
            except Exception as exc:
                errors += 1
                self.stderr.write(self.style.ERROR(
                    f"  ERROR subiendo {path.name}: {exc}"
                ))

        mode = "DRY-RUN" if dry_run else "Subida"
        self.stdout.write(self.style.SUCCESS(
            f"{mode} completada: {uploaded} {'planificados' if dry_run else 'subidos'}, "
            f"{skipped} sin cambios, {errors} errores."
        ))
        if errors:
            raise CommandError(f"Se encontraron {errors} errores al subir videos.")
