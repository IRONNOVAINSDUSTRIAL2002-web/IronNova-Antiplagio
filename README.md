# IronNova Integrity

Aplicacion privada local de IronNova Industrial para revisar similitud contra documentos propios, coincidencias web publicas y senales orientativas de escritura con IA. Genera un documento senalado y un certificado de revision.

## Como ejecutar

Usa el Python incluido con Codex:

```powershell
& 'C:\Users\wilia\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' server.py
```

Luego abre:

```text
http://127.0.0.1:8765
```

Tambien puedes abrirlo con el enlace personalizado:

```text
http://127.0.0.1:8765/ironnova-antiplagio
```

## Uso

1. Pega el texto o sube un archivo principal `.txt`, `.md`, `.rtf`, `.pdf` o `.docx`.
2. Sube documentos propios para comparar.
3. Activa la comparacion web si quieres revisar coincidencias publicas de internet.
4. Pulsa **Analizar ahora**.

Cada revision guarda un JSON, un documento senalado y un certificado en la carpeta `reports`.

## Privacidad

Por defecto el servidor solo escucha en `127.0.0.1`, asi que la pagina queda disponible solamente en esta computadora. Si subes el proyecto a GitHub, crea el repositorio como **Private**.

## Subir a GitHub privado

```powershell
git init
git add .
git commit -m "Initial IronNova Integrity app"
git branch -M main
git remote add origin https://github.com/TU-USUARIO/ironnova-integrity.git
git push -u origin main
```

Antes de subir, revisa si quieres excluir reportes locales. Puedes agregar `reports/` a `.gitignore` si esos reportes tienen documentos sensibles.

## Notas honestas

- Acepta archivos de hasta 250 MB por revision.
- No reemplaza bases privadas como Turnitin.
- La deteccion de IA no es prueba definitiva; muestra senales para orientar la revision.
- La revision web depende de resultados publicos y de la conexion disponible.
