import subprocess
import re
from logger import log_info, log_erreur
import etat

class TestReseau:
    def __init__(self):
        self.cible = "mt5.exness.com"
    
    def mesurer_latence(self):
        """Ping vers Exness, retourne latence ms ou None"""
        try:
            # Ping 1 fois, timeout 2 secondes
            result = subprocess.run(
                ["ping", "-c", "1", "-W", "2", self.cible],
                capture_output=True,
                text=True,
                timeout=3
            )
            
            # Extraire temps (format Linux)
            match = re.search(r"time=(\d+\.?\d*) ms", result.stdout)
            if match:
                latence = float(match.group(1))
                log_info("Reseau", f"Latence mesurée: {latence:.1f} ms")
                return latence
            
            log_erreur("Reseau", "Impossible d'extraire latence")
            return None
            
        except subprocess.TimeoutExpired:
            log_erreur("Reseau", "Ping timeout (>2s)")
            return 999  # Latence très haute
        except Exception as e:
            log_erreur("Reseau", f"Erreur ping: {str(e)}")
            return None
    
    def mettre_a_jour_mode(self):
        """Mesure latence et met à jour etat.mode_actuel"""
        latence = self.mesurer_latence()
        
        if latence is not None:
            ancien_mode = etat.etat.mode_actuel
            etat.etat.set_mode_par_latence(latence)
            
            if ancien_mode != etat.etat.mode_actuel:
                log_info("Reseau", f"Mode changé: {ancien_mode} -> {etat.etat.mode_actuel}")
                return True  # Changement détecté
        
        return False

reseau = TestReseau()