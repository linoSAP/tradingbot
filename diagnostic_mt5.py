#!/usr/bin/env python3
import socket
import subprocess
import sys

print("=== DIAGNOSTIC MT5LINUX ===\n")

# 1. Vérifier que MT5 tourne
print("1. Vérification processus MT5:")
result = subprocess.run(["ps", "aux"], capture_output=True, text=True)
if "terminal64.exe" in result.stdout:
    print("   ✅ MT5 est en cours d'exécution")
else:
    print("   ❌ MT5 n'est pas en cours d'exécution")
    print("   → Lance MT5 via Wine puis connecte-toi a ton compte")

# 2. Vérifier le bridge mt5linux
print("\n2. Vérification bridge mt5linux:")
try:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    result = sock.connect_ex(('127.0.0.1', 56789))
    if result == 0:
        print("   ✅ Bridge mt5linux actif sur port 56789")
    else:
        print("   ⚠️ Bridge non détecté sur port 56789")
    sock.close()
except:
    print("   ⚠️ Impossible de vérifier le bridge")

# 3. Tester import simple
print("\n3. Test import mt5linux:")
try:
    import mt5linux
    print(f"   ✅ Module mt5linux trouvé")
    print(f"   📍 Path: {mt5linux.__file__}")
except ImportError as e:
    print(f"   ❌ Module non trouvé: {e}")
    sys.exit(1)

# 4. Tester connexion
print("\n4. Test connexion MT5:")
try:
    from mt5linux import MetaTrader5
    from config import MT5
    
    print(f"   Login: {MT5.login}")
    print(f"   Server: {MT5.server}")
    
    mt5 = MetaTrader5()
    
    print("   Tentative d'initialisation...")
    # Essayer avec différents paramètres
    connected = mt5.initialize()
    
    if not connected:
        print("   Tentative avec login/password...")
        connected = mt5.initialize(
            login=MT5.login,
            password=MT5.password,
            server=MT5.server
        )
    
    if connected:
        print("   ✅ CONNEXION RÉUSSIE !")
        account = mt5.account_info()
        if account:
            print(f"   💰 Solde: {account.balance} USD")
        mt5.shutdown()
    else:
        print("   ❌ Échec connexion")
        print("\nSolutions possibles:")
        print("   1. Dans MT5: Outils → Options → Expert Advisors")
        print("   2. Coche 'Autoriser les connexions automatiques'")
        print("   3. Redémarre MT5")
        
except Exception as e:
    print(f"   ❌ Exception: {e}")
    import traceback
    traceback.print_exc()

print("\n=== FIN DIAGNOSTIC ===")
