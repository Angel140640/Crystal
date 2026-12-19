#!/usr/bin/env python3
"""Registra os tickets do WhatsApp no app.py do serviço api (idempotente, com backup).
Uso (dentro de crystal/api):  python3 patch_api_whatsapp.py app.py
Desfazer: cp app.py.bak_whatsapp app.py
"""
import shutil, sys

BLOCO = '''# >>> whatsapp-tickets
import whatsapp_tickets as _whatsapp_tickets
_whatsapp_tickets.register(app)
# <<< whatsapp-tickets


'''
ANCORA = 'if __name__ == "__main__":'

def main(path):
    src = open(path, encoding="utf-8").read()
    if "# >>> whatsapp-tickets" in src:
        print("já aplicado — nada a fazer"); return 0
    if src.count(ANCORA) != 1:
        print(f"ERRO: âncora {ANCORA!r} não encontrada exatamente 1x. Nada foi alterado."); return 1
    shutil.copyfile(path, path + ".bak_whatsapp")
    open(path, "w", encoding="utf-8").write(src.replace(ANCORA, BLOCO + ANCORA, 1))
    print("ok — backup em", path + ".bak_whatsapp"); return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "app.py"))

