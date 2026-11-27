import random
import sys
from pathlib import Path
from schedule_opt import machine

#DEFENITIONS
MIN_VAL_PROD = 0.0
MAX_VAL_PROD = 25.0
#MACHINES
COSUMES  = [0,0]
TIMES    = [0,0]
COOLDOWN = [0,0]


def generate_productions(days:int, grain:int, MIN_VAL_PROD:float, MAX_VAL_PROD:float):
    productions = list()
    for _ in range(days * grain):
        p = round(random.uniform(MIN_VAL_PROD, MAX_VAL_PROD), 2)
        productions.append(p)
    return productions


def generate_machines(n_machines: int, COSUMES:list, TIMES:list, COOLDOWN:list)->list[machine]:
    machines = list()
    for _ in range(n_machines):
        m = (random.randint(50,70), random.randint(1,5), random.randint(1,3))
        machines.append(m)
    return machines


def write_to_file(prod, machines, file_name = "AutoInputs.txt"):

    with open(file_name, 'w') as f:
        for val in prod:
            f.write(f"{int(val)} ") #FIXME allow for float prod values
        
        f.write("\n")

        for m in machines:
            for mparam in m:
                f.write(f"{mparam} ")
            
            f.write("\n")



def bulk_generation(N, basedir):
    for i in range(1, N+1):
        gp = generate_productions(7, 24)
        gm = generate_machines(10)
        write_to_file(gp, gm, file_name=f"{basedir}/Autoinputs_{i}.in")


basedir= Path("./test_inputs")
basedir.mkdir(parents=True, exist_ok=True)
bulk_generation(10, basedir)



