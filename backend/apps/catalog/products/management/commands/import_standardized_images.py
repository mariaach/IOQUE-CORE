"""Sincroniza la galería estandarizada de 6 imágenes por producto.

Fuente esperada (montada en /Recursos dentro del contenedor):
    /Recursos/img-standardized/<Raza>/<orden>-img-<Raza>-<rol>.<ext>

Roles soportados:
    real, keychain, keychain-hand, keychain-used, keychain-dimension,
    keychain-real (y ``keychain.jpg`` como alias legado de ``keychain-real``).

El orden del carrusel SIEMPRE se normaliza por rol, sin depender del prefijo
numérico de origen (que varía entre carpetas):
    KEYCHAIN_REAL (0), REAL (1), KEYCHAIN (2), KEYCHAIN_HAND (3),
    KEYCHAIN_USED (4), KEYCHAIN_DIMENSION (5).

Uso:
    python manage.py import_standardized_images --dry-run
    python manage.py import_standardized_images
    python manage.py import_standardized_images --sku KEY-000078
"""

import re
import unicodedata
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from PIL import Image, UnidentifiedImageError

from apps.catalog.products.models import Product, ProductImage
from apps.catalog.products.services import (
    _clear_imagekit_cache,
    _regenerate_product_thumbnails,
)

DEFAULT_SOURCE_DIR = "/Recursos/img-standardized"
MAX_DIM = 1200

# Alias explícitos para carpetas cuyo nombre no coincide con el slug/nombre
# normalizado del producto en la base de datos.
FOLDER_SKU_ALIASES = {
    "corgi": "KEY-000087",                 # Corgi Galés
    "dachshund": "KEY-000096",             # Salchicha
    "jack-russell-terrier": "KEY-000090",  # Jack Russell (slug legado jack-rusell)
    "pitbull": "KEY-000093",               # Pitbull Terrier
}

FILENAME_RE = re.compile(
    r"^(?P<slot>\d+)-img-(?P<breed>.+?)-"
    r"(?P<role>keychain-hand|keychain-used|keychain-dimension|keychain-real|keychain|real)"
    r"\.(?P<ext>png|jpe?g|webp)$",
    re.IGNORECASE,
)

# (rol en nombre de archivo, ImageType, sort_order, etiqueta alt, caption)
LAYOUT = [
    ("KEYCHAIN_REAL", ProductImage.ImageType.KEYCHAIN_REAL, 0, "Llavero real", "Llavero de {name} terminado"),
    ("REAL", ProductImage.ImageType.REAL, 1, "Real", "Diseño principal de {name}"),
    ("KEYCHAIN", ProductImage.ImageType.KEYCHAIN, 2, "Llavero", "Llavero de {name}"),
    ("KEYCHAIN_HAND", ProductImage.ImageType.KEYCHAIN_HAND, 3, "Llavero en mano", "Llavero de {name} en mano"),
    ("KEYCHAIN_USED", ProductImage.ImageType.KEYCHAIN_USED, 4, "Llavero en uso", "Llavero de {name} en uso"),
    ("KEYCHAIN_DIMENSION", ProductImage.ImageType.KEYCHAIN_DIMENSION, 5, "Dimensiones", "Medidas del llavero de {name}"),
]


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^a-z0-9]+", "-", value.lower())
    return value.strip("-")


def _resolve_role(raw_role: str, slot: int, ext: str) -> str:
    raw = raw_role.lower()
    if raw == "real":
        return "REAL"
    if raw == "keychain-hand":
        return "KEYCHAIN_HAND"
    if raw == "keychain-used":
        return "KEYCHAIN_USED"
    if raw == "keychain-dimension":
        return "KEYCHAIN_DIMENSION"
    if raw == "keychain-real":
        return "KEYCHAIN_REAL"
    # "keychain": los PNG (slots 1/2) son el render del llavero; los JPG
    # (p. ej. 3-img-BostonTerrier-keychain.jpg) son la foto del llavero real.
    if ext in (".jpg", ".jpeg") or slot > 2:
        return "KEYCHAIN_REAL"
    return "KEYCHAIN"


def _prepare_image(path: Path, out_ext: str) -> bytes:
    try:
        with Image.open(path) as img:
            img.load()
            if max(img.size) > MAX_DIM:
                img.thumbnail((MAX_DIM, MAX_DIM), Image.Resampling.LANCZOS)

            buf = BytesIO()
            if out_ext == ".jpg":
                if img.mode in ("RGBA", "LA", "P"):
                    rgba = img.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.split()[-1])
                    img = background
                elif img.mode != "RGB":
                    img = img.convert("RGB")
                img.save(buf, format="JPEG", quality=88, optimize=True, progressive=True)
            elif out_ext == ".png":
                if img.mode == "P":
                    img = img.convert("RGBA" if "transparency" in img.info else "RGB")
                elif img.mode not in ("RGB", "RGBA", "L"):
                    img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
                img.save(buf, format="PNG", optimize=True)
            elif out_ext == ".webp":
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
                img.save(buf, format="WEBP", quality=88)
            else:
                raise ValueError(f"Extensión no soportada: {out_ext}")
            data = buf.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError(f"No se pudo procesar {path.name}: {exc}") from exc

    if len(data) > ProductImage.MAX_UPLOAD_SIZE:
        raise ValueError(
            f"{path.name} supera el máximo de "
            f"{ProductImage.MAX_UPLOAD_SIZE // (1024 * 1024)} MB"
        )
    return data


class Command(BaseCommand):
    help = (
        "Sincroniza las 6 imágenes estandarizadas de cada producto desde "
        "/Recursos/img-standardized, las sube a R2 y regenera thumbnails."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dir",
            default=DEFAULT_SOURCE_DIR,
            help=f"Carpeta raíz de imágenes estandarizadas (default: {DEFAULT_SOURCE_DIR})",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Mostrar el plan sin modificar la base de datos ni R2.",
        )
        parser.add_argument(
            "--no-thumbnails",
            action="store_true",
            help="No limpiar caché ni regenerar thumbnails/medium en ImageKit.",
        )
        parser.add_argument(
            "--sku",
            action="append",
            dest="skus",
            default=[],
            metavar="SKU",
            help="Sincronizar solo este SKU (puede repetirse).",
        )

    def _parse_folder(self, folder: Path):
        entries = {}
        errors = []
        files = sorted(
            f for f in folder.iterdir() if f.is_file() and not f.name.startswith(".")
        )
        for path in files:
            match = FILENAME_RE.match(path.name)
            if not match:
                errors.append(f"{folder.name}: archivo con nombre no estándar: {path.name}")
                continue
            ext = "." + match.group("ext").lower()
            slot = int(match.group("slot"))
            role = _resolve_role(match.group("role"), slot, ext)
            if role in entries:
                errors.append(
                    f"{folder.name}: rol duplicado {role} "
                    f"({entries[role]['source_name']} y {path.name})"
                )
                continue
            entries[role] = {
                "path": path,
                "out_ext": ".jpg" if ext in (".jpg", ".jpeg") else ext,
                "source_name": path.name,
            }

        expected = [row[0] for row in LAYOUT]
        missing = [role for role in expected if role not in entries]
        if missing:
            errors.append(f"{folder.name}: faltan roles: {', '.join(missing)}")
        if len(files) != len(LAYOUT):
            errors.append(
                f"{folder.name}: se esperan {len(LAYOUT)} imágenes y hay {len(files)}"
            )
        return entries, errors

    def _match_product(self, folder_name: str, by_sku, by_slug, by_name):
        key = _normalize(folder_name)
        alias_sku = FOLDER_SKU_ALIASES.get(key)
        if alias_sku and alias_sku in by_sku:
            return by_sku[alias_sku], "alias"

        matches = []
        for index in (by_slug, by_name):
            for product in index.get(key, []):
                if product not in matches:
                    matches.append(product)
        if len(matches) == 1:
            return matches[0], "slug/nombre"
        if len(matches) > 1:
            return None, "ambiguo"
        return None, "sin coincidencia"

    def _sync_product(self, product, entries, *, dry_run, no_thumbnails):
        name = getattr(product, "_es_name", product.sku)
        product_images = list(product.images.all())
        existing_by_order = {}
        for img in product_images:
            existing_by_order.setdefault(img.sort_order, img)

        planned = []
        for role_key, img_type, sort_order, label, caption_tpl in LAYOUT:
            entry = entries[role_key]
            img = existing_by_order.get(sort_order)
            filename = f"{img_type.value.lower()}_{sort_order}{entry['out_ext']}"
            expected_key = f"products/{product.sku}/{filename}"
            planned.append({
                "img": img,
                "img_type": img_type,
                "sort_order": sort_order,
                "label": label,
                "caption": caption_tpl.format(name=name),
                "entry": entry,
                "filename": filename,
                "expected_key": expected_key,
            })

        if dry_run:
            self.stdout.write(f"  {product.sku} {name}:")
            for item in planned:
                action = "actualizar" if item["img"] else "crear"
                current = item["img"].image.name if item["img"] and item["img"].image else "(sin archivo)"
                self.stdout.write(
                    f"    [{item['sort_order']}] {item['img_type'].value:<18} "
                    f"{item['entry']['source_name']} -> {item['expected_key']} "
                    f"({action}; actual: {current})"
                )
            return len(planned)

        # Procesar las 6 imágenes en memoria antes de tocar la BD/R2.
        prepared = []
        for item in planned:
            data = _prepare_image(item["entry"]["path"], item["entry"]["out_ext"])
            prepared.append((item, data))

        uploaded = 0
        with transaction.atomic():
            old_keys = set()
            for item, data in prepared:
                img = item["img"]
                if img is None:
                    img = ProductImage(
                        product=product,
                        type=item["img_type"],
                        sort_order=item["sort_order"],
                    )
                else:
                    if img.image and img.image.name:
                        old_keys.add(img.image.name)
                    img.type = item["img_type"]
                    img.sort_order = item["sort_order"]

                if not (img.alt_text or "").strip():
                    img.alt_text = f"{name} - {item['label']}"
                if not (img.caption or "").strip():
                    img.caption = item["caption"]

                img.image.save(item["filename"], ContentFile(data), save=False)
                img.save()
                uploaded += 1

            for old_name in old_keys:
                if not old_name.startswith(f"products/{product.sku}/"):
                    continue
                if any(
                    item["img"] is not None and item["img"].image.name == old_name
                    for item in planned
                ):
                    continue
                try:
                    default_storage.delete(old_name)
                except Exception:
                    self.stderr.write(self.style.WARNING(
                        f"  No se pudo borrar objeto antiguo {old_name}"
                    ))

        if not no_thumbnails:
            _clear_imagekit_cache(product.sku)
            _regenerate_product_thumbnails(product.id)

        return uploaded

    def handle(self, *args, **options):
        source_dir = Path(options["dir"])
        if not source_dir.is_dir():
            raise CommandError(
                f"No existe el directorio de imágenes estandarizadas: {source_dir}. "
                "Copia la carpeta estandarizada a /Recursos/img-standardized."
            )

        dry_run = options["dry_run"]
        no_thumbnails = options["no_thumbnails"]
        only_skus = {sku.upper() for sku in (options.get("skus") or [])}

        products = list(
            Product.objects.select_related("category")
            .prefetch_related("translations", "images")
            .order_by("sku")
        )
        by_sku = {}
        by_slug = {}
        by_name = {}
        for product in products:
            es = next((t for t in product.translations.all() if t.language == "es"), None)
            product._es_name = es.name if es else product.sku
            by_sku[product.sku] = product
            if es:
                by_slug.setdefault(_normalize(es.slug), []).append(product)
                by_name.setdefault(_normalize(es.name), []).append(product)

        folders = sorted(
            p for p in source_dir.iterdir() if p.is_dir() and not p.name.startswith(".")
        )
        if not folders:
            raise CommandError(f"No se encontraron carpetas en {source_dir}")

        plans = []
        errors = []
        matched_skus = set()
        unmatched_folders = []

        for folder in folders:
            entries, folder_errors = self._parse_folder(folder)
            product, reason = self._match_product(
                folder.name, by_sku, by_slug, by_name
            )
            if not product:
                unmatched_folders.append((folder.name, reason))
                continue
            matched_skus.add(product.sku)
            if folder_errors:
                errors.extend(folder_errors)
                continue
            if only_skus and product.sku not in only_skus:
                continue
            plans.append((product, folder, entries))

        if not plans and not errors:
            self.stdout.write(self.style.WARNING(
                "No hay productos para sincronizar con el filtro indicado."
            ))

        synced_products = 0
        synced_images = 0
        for product, folder, entries in plans:
            action = "DRY-RUN" if dry_run else "SYNC"
            self.stdout.write(
                f"[{action}] {product.sku} {getattr(product, '_es_name', product.sku)} "
                f"<- {folder.name}"
            )
            try:
                count = self._sync_product(
                    product, entries,
                    dry_run=dry_run,
                    no_thumbnails=no_thumbnails,
                )
            except Exception as exc:
                errors.append(f"{product.sku} ({folder.name}): {exc}")
                self.stderr.write(self.style.ERROR(f"  ERROR: {exc}"))
                continue
            synced_products += 1
            synced_images += count

        dog_products_without_folder = [
            p for p in products
            if p.sku.startswith("KEY-") and p.sku not in matched_skus
        ]

        if unmatched_folders:
            self.stdout.write(self.style.WARNING(
                "Carpetas sin producto en la BD (omitidas):"
            ))
            for folder_name, reason in unmatched_folders:
                self.stdout.write(f"  - {folder_name} ({reason})")

        if dog_products_without_folder:
            self.stdout.write(self.style.WARNING(
                "Productos KEY sin carpeta estandarizada (conservan sus imágenes):"
            ))
            for product in dog_products_without_folder:
                self.stdout.write(f"  - {product.sku} {getattr(product, '_es_name', product.sku)}")

        mode = "DRY-RUN" if dry_run else "Sincronización"
        self.stdout.write(self.style.SUCCESS(
            f"{mode} completada: {synced_products} productos, "
            f"{synced_images} imágenes {'planificadas' if dry_run else 'subidas/actualizadas'}."
        ))

        if errors:
            for error in errors:
                self.stderr.write(self.style.ERROR(f"  {error}"))
            raise CommandError(
                f"Se encontraron {len(errors)} errores durante la sincronización."
            )
