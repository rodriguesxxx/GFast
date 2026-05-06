import unittest
import shutil
import subprocess
import sys


def _is_windows() -> bool:
    return sys.platform == "win32"


def _rclone_bin() -> str:
    if _is_windows():
        if shutil.which("rclone"):
            return "rclone"
        if shutil.which("rclone.exe"):
            return "rclone.exe"
    return "rclone"


class TestRcloneNoPATH(unittest.TestCase):

    def test_rclone_encontrado_no_path(self):
        """rclone ou rclone.exe deve estar acessível via PATH."""
        encontrado = (
            shutil.which("rclone") is not None or
            shutil.which("rclone.exe") is not None
        )
        self.assertTrue(
            encontrado,
            "rclone NÃO encontrado no PATH.\n"
            "Windows: https://rclone.org/downloads/ ou  winget install Rclone.Rclone\n"
            "Linux:   sudo apt install rclone"
        )

    def test_rclone_executavel(self):
        """rclone deve responder ao comando 'version' sem erros."""
        bin_ = _rclone_bin()
        try:
            result = subprocess.run(
                [bin_, "version"],
                capture_output=True, text=True, timeout=10
            )
            self.assertEqual(
                result.returncode, 0,
                f"rclone version retornou código {result.returncode}.\n"
                f"stderr: {result.stderr.strip()}"
            )
        except FileNotFoundError:
            self.fail(f"Binário '{bin_}' não encontrado — verifique o PATH.")
        except subprocess.TimeoutExpired:
            self.fail("rclone version demorou mais de 10s — possível problema de instalação.")

    def test_rclone_versao_minima(self):
        """rclone deve ser v1.60 ou superior."""
        bin_ = _rclone_bin()
        try:
            out = subprocess.check_output(
                [bin_, "version"], text=True, timeout=10
            )
            primeira_linha = out.splitlines()[0]  # ex: "rclone v1.74.0"
            partes = primeira_linha.strip().split()
            versao_str = partes[1].lstrip("v")    # "1.74.0"
            major, minor, *_ = versao_str.split(".")
            versao_tuple = (int(major), int(minor))
            self.assertGreaterEqual(
                versao_tuple, (1, 60),
                f"Versão do rclone ({versao_str}) é antiga. Atualize para v1.60+."
            )
        except Exception as e:
            self.fail(f"Não foi possível verificar a versão do rclone: {e}")


if __name__ == "__main__":
    unittest.main(verbosity=2)