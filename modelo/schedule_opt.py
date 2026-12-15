import csv
from pathlib import Path
import sys
import time


class Machine:

    def __init__(self, power: float, duration: int, times: int = 1):
        self.power = float(power)
        self.duration = int(duration)
        self.cooldown = None
        self.times = int(times)

    def __str__(self):
        return f"Power: {self.power}, Duration: {self.duration}, Activations: {self.times}"


class AddMove:
    def __init__(self, neighbourhood: "AppendNeighbourhood", machine_idx: int, start_time: int):
        self.neighbourhood = neighbourhood
        self.machine_idx = machine_idx
        self.start_time = start_time

    def lower_bound_increment(self, solution: "Solution") -> float:
        machine = solution.problem.machines[self.machine_idx]
        cost = 0.0
        for offset in range(machine.duration):
            time_slot = self.start_time + offset
            cost += max(0.0, machine.power - solution.problem.productions[time_slot])
        return cost

    def apply_move(self, solution: "Solution") -> "Solution":
        machine = solution.problem.machines[self.machine_idx]
        increment = self.lower_bound_increment(solution)
        solution.positions[self.machine_idx].append(self.start_time)

        for offset in range(machine.duration):
            solution.occupation[self.start_time + offset] = 1

        solution.machines_count[self.machine_idx] += 1
        solution.cost += increment
        return solution


class AppendNeighbourhood:
    def __init__(self, problem: "Problem"):
        self.problem = problem

    def moves(self, solution: "Solution"):
        horizon = len(self.problem.productions)

        for machine_idx in range(self.problem.machines_count):
            machine = self.problem.machines[machine_idx]
            duration = machine.duration

            if solution.machines_count[machine_idx] >= machine.times:
                continue

            for start_time in range(horizon - duration + 1):
                if any(
                    solution.occupation[start_time + offset]
                    for offset in range(duration)
                ):
                    continue
                yield AddMove(self, machine_idx, start_time)


class Solution:
    def __init__(self, problem: "Problem", positions: dict[int, list[int]] | None = None):
        self.problem = problem
        if positions is None:
            self.positions = {
                machine_idx: [] for machine_idx in range(problem.machines_count)
            }
        else:
            self.positions = positions

        self.occupation = [int(hour in problem.blocked_hours)
                           for hour in range(len(problem.productions))]
        self.machines_count = [0 for _ in range(problem.machines_count)]
        self.cost = 0.0

    @property
    def _cost(self):
        return self.cost

    @_cost.setter
    def _cost(self, value):
        self.cost = value

    def is_feasible(self) -> bool:
        return all(
            self.machines_count[machine_idx] == self.problem.machines[machine_idx].times
            for machine_idx in range(self.problem.machines_count)
        )

    def objective_value(self):
        if not self.is_feasible():
            return None
        return self.cost

    def lower_bound(self):
        return self.cost

    def copy_solution(self) -> "Solution":
        new_solution = Solution(
            self.problem,
            {
                machine_idx: timestamps.copy()
                for machine_idx, timestamps in self.positions.items()
            },
        )
        new_solution.occupation = self.occupation.copy()
        new_solution.machines_count = self.machines_count.copy()
        new_solution.cost = self.cost
        return new_solution

    def eval_solution(self) -> float:
        paid_consumption = 0.0
        for machine_idx, timestamps in self.positions.items():
            machine = self.problem.machines[machine_idx]
            for start_time in timestamps:
                for offset in range(machine.duration):
                    time_slot = start_time + offset
                    production_at_slot = self.problem.productions[time_slot]
                    paid_consumption += max(0.0, machine.power - production_at_slot)
        return paid_consumption

    def to_textio(self, file) -> None:
        """Write one tab-separated row per scheduled machine activation."""
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(("machine_idx", "start_hour", "end_hour", "power_kw", "energy_kwh"))
        allocations = []
        for machine_idx, starts in self.positions.items():
            machine = self.problem.machines[machine_idx]
            for start_hour in starts:
                allocations.append((start_hour, machine_idx, machine))
        for start_hour, machine_idx, machine in sorted(allocations):
            writer.writerow((
                machine_idx,
                start_hour,
                start_hour + machine.duration,
                f"{machine.power:.6f}",
                f"{machine.power * machine.duration:.6f}",
            ))

    def __str__(self):
        positions_str = f"Positions: {self.positions}"
        cost_str = f"Cost: {self.objective_value()}"
        feasibility_str = f"Feasible: {self.is_feasible()}"
        return f"{positions_str}\n{cost_str}\n{feasibility_str}"


class Problem:
    def __init__(
        self,
        productions: list[int | float],
        machines: list[Machine],
        blocked_hours: set[int] | None = None,
    ):
        self.machines = machines
        self.productions = productions
        self.machines_count = len(machines)
        self.blocked_hours = set(blocked_hours or ())
        self._cached_construction_neighbourhood = None

    @property
    def M(self):
        return self.machines

    @property
    def P(self):
        return self.productions

    @property
    def n_m(self):
        return self.machines_count

    def __str__(self):
        result = "Machines: \n"
        for machine_idx, machine in enumerate(self.machines):
            result += f"M{machine_idx}:> {machine}\n"
        result += f"PANEL PROD :{self.productions}"
        return result

    def empty_solution(self) -> Solution:
        return Solution(
            self,
            {machine_idx: [] for machine_idx in range(self.machines_count)},
        )

    def construction_neighbourhood(self) -> AppendNeighbourhood:
        if self._cached_construction_neighbourhood is None:
            self._cached_construction_neighbourhood = AppendNeighbourhood(self)
        return self._cached_construction_neighbourhood

    @staticmethod
    def is_valid(machines: list[Machine], horizon: int) -> bool:
        total_duration = sum(int(machine.duration) * int(machine.times) for machine in machines)
        return total_duration <= horizon

    @classmethod
    def from_textio(cls, file):
        machines = []
        first_line = file.readline()
        if not first_line:
            return cls([], [])
        productions = list(map(int, first_line.split()))

        while True:
            line = file.readline()
            if not line or not line.strip():
                break
            parts = list(map(float, line.split()))
            if not parts:
                break
            if len(parts) == 2:
                power, duration = parts
                times = 1
            else:
                power, duration, times = parts[:3]
            machines.append(Machine(power, int(duration), int(times)))

        return cls(productions, machines)

    def all_solutions_no_collisions(
        self,
        current_machine_idx: int,
        schedule: list,
        occupied: list[bool],
        current_cost: float,
        best_cost: float,
        best_schedule: list,
    ):
        if current_cost >= best_cost:
            return best_cost, best_schedule

        if current_machine_idx == self.machines_count:
            return current_cost, schedule.copy()

        machine = self.machines[current_machine_idx]
        duration = machine.duration
        total_time_slots = len(self.productions)

        for start_time in range(total_time_slots - duration + 1):
            if any(occupied[time_slot] for time_slot in range(start_time, start_time + duration)):
                continue

            added_cost = sum(
                max(0.0, machine.power - self.productions[time_slot])
                for time_slot in range(start_time, start_time + duration)
            )

            schedule.append((machine, start_time))

            for time_slot in range(start_time, start_time + duration):
                occupied[time_slot] = True

            best_cost, best_schedule = self.all_solutions_no_collisions(
                current_machine_idx + 1,
                schedule,
                occupied,
                current_cost + added_cost,
                best_cost,
                best_schedule,
            )

            schedule.pop()

            for time_slot in range(start_time, start_time + duration):
                occupied[time_slot] = False

        return best_cost, best_schedule

    def heuristic_solution(self) -> Solution:
        solution = self.empty_solution()
        neighbourhood = self.construction_neighbourhood()
        while not solution.is_feasible():
            move = min(
                neighbourhood.moves(solution),
                key=lambda candidate: candidate.lower_bound_increment(solution),
                default=None,
            )
            if move is None:
                return solution
            move.apply_move(solution)
        return solution

    def solve(self):
        return self.all_solutions_no_collisions(
            0,
            [],
            [hour in self.blocked_hours for hour in range(len(self.productions))],
            0.0,
            float("inf"),
            [],
        )


# Backward compatibility aliases
machine = Machine
problem = Problem
solution = Solution


def run_problem(input_file_path: str):
    with open(input_file_path) as file:
        problem_instance = Problem.from_textio(file)
    print(problem_instance)
    return problem_instance.solve()


def run_multiple_problems(files_dir: Path):
    all_results = list()
    for file_path in files_dir.iterdir():
        if not file_path.is_file():
            continue

        start_time = time.time()
        best_cost, best_schedule = run_problem(str(file_path))
        end_time = time.time()

        all_results.append((best_cost, end_time - start_time))
    return all_results


def main():
    problem_instance = Problem.from_textio(sys.stdin)
    print(problem_instance)
    solution_instance = problem_instance.heuristic_solution()
    print("Best Solution Found")
    print(solution_instance)
    print("Objective value: ")
    print(solution_instance.objective_value())


if __name__ == "__main__":
    main()
