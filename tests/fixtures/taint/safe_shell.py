import shlex
import subprocess

name = input()
subprocess.run(["printf", "%s", name])
subprocess.run("printf %s " + shlex.quote(name), shell=True)
