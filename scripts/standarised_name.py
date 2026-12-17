import os
import zipfile
from pathlib import Path

SOURCE_DIR = Path("/home/bayron/Documents/PROYECTOS/IOQUE/PersonalizadoPerritos")
OUTPUT_DIR = Path("/home/bayron/Documents/PROYECTOS/IOQUE/PersonalizadoPerritos-Estandarizado")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def clean_breed_name(filename_stem):
    # Convierte "Akita Inu" o "Akita_Inu" en "AkitaInu" para el nombre del archivo
    # Y el directorio principal en "Akita-Inu"
    dir_name = filename_stem.replace(" ", "-").replace("_", "-")
    file_name_part = filename_stem.replace(" ", "").replace("_", "")
    return dir_name, file_name_part

for zip_path in sorted(SOURCE_DIR.glob("*.zip")):
    breed_original = zip_path.stem
    dir_name, file_name_part = clean_breed_name(breed_original)
    
    target_dir = OUTPUT_DIR / dir_name
    target_dir.mkdir(parents=True, exist_ok=True)
    
    with zipfile.ZipFile(zip_path, 'r') as zf:
        files = [f for f in zf.namelist() if not f.endswith('/') and '__MACOSX' not in f]
        
        # Clasificar archivos por tipo basado en extensiones o nombres internos
        pngs = sorted([f for f in files if f.lower().endswith('.png')])
        jpgs = sorted([f for f in files if f.lower().endswith(('.jpg', '.jpeg'))])
        
        # Asignación inteligente según el estándar de la estructura de 6 elementos:
        # 1. png principal (ej: -real.png o -keychain.png)
        # 2. segundo png si existe, o primer jpg
        # 3, 4, 5, 6. el resto de jpgs de contexto (hand, used, dimension, real)
        
        assigned = {}
        
        # 1. Primer PNG suele ser el render principal o el vector/recorte principal
        if pngs:
            assigned[1] = (pngs[0], f"1-img-{file_name_part}-real.png")
            # Si hay un segundo PNG (ej: recorte alternativo)
            if len(pngs) > 1:
                assigned[2] = (pngs[1], f"2-img-{file_name_part}-keychain.png")
        
        # Asignar los JPGs restantes secuencialmente a los slots 2 al 6
        jpg_roles = ["keychain", "keychain-hand", "keychain-used", "keychain-dimension", "keychain-real"]
        
        current_slot = 2 if not pngs or len(pngs) == 1 else 3
        for idx, jpg in enumerate(jpgs):
            if current_slot > 6:
                current_slot = 6
            role = jpg_roles[min(idx, len(jpg_roles)-1)]
            ext = Path(jpg).suffix.lower()
            assigned[current_slot] = (jpg, f"{current_slot}-img-{file_name_part}-{role}{ext}")
            current_slot += 1

        # Extraer y renombrar físicamente
        for slot, (internal_name, new_filename) in sorted(assigned.items()):
            dest_path = target_dir / new_filename
            with zf.open(internal_name) as source, open(dest_path, "wb") as target:
                target.write(source.read())
                
    print(f"[{dir_name}] -> {len(assigned)} imágenes estandarizadas correctamente.")

print("\n¡Proceso de estandarización finalizado con éxito!")