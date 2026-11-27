#!/usr/bin/env python3
"""
visualize_schedule.py - Interactive & CLI Schedule Visualizer

Visualizes the solar production profile from an input file alongside the 
machine schedule recommendation produced by schedule_opt.py.

Can be run directly via:
    python visualize_schedule.py test_inputs/Autoinputs_1.in
    python visualize_schedule.py < test_inputs/Autoinputs_1.in
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from pathlib import Path
from typing import Dict, List, Tuple, Any

# Import from existing project files without modifying them
try:
    from schedule_opt import Problem, Machine, Solution, alg
except ImportError:
    # If run from outside directory
    sys.path.insert(0, str(Path(__file__).parent.resolve()))
    from schedule_opt import Problem, Machine, Solution, alg


def solve_schedule(problem: Problem, solver_name: str = "greedy") -> Tuple[Solution, List[Dict[str, Any]]]:
    """
    Computes schedule recommendation and builds detailed allocation records.
    """
    if solver_name.lower() == "exact":
        # Check if problem can be solved with exact branch-and-bound
        best_cost, best_schedule = problem.solve()
        # Convert best_schedule (list of (machine, start_time)) into a Solution object
        sol = Solution(problem)
        for machine, start_time in best_schedule:
            # Find machine index
            idx = problem.machines.index(machine)
            sol.positions[idx].append(start_time)
            for offset in range(machine.duration):
                sol.occupation[start_time + offset] = 1
            sol.machines_count[idx] += 1
        sol.cost = best_cost
    else:
        # Default recommendation algorithm as used in schedule_opt.py main()
        sol = alg.greedy_construction(problem)

    horizon = len(problem.productions)
    
    # Build detailed allocation entries
    allocations = []
    for machine_idx, start_times in sol.positions.items():
        mach = problem.machines[machine_idx]
        for act_idx, start_time in enumerate(sorted(start_times)):
            end_time = start_time + mach.duration
            time_slots = list(range(start_time, end_time))
            solar_available = [problem.productions[t] if t < horizon else 0 for t in time_slots]
            paid_grid = sum(max(0.0, mach.power - p) for p in solar_available)
            solar_used = sum(min(mach.power, p) for p in solar_available)
            total_energy = mach.power * mach.duration
            solar_pct = (solar_used / total_energy * 100.0) if total_energy > 0 else 100.0

            allocations.append({
                "machine_id": machine_idx,
                "activation_index": act_idx + 1,
                "power": mach.power,
                "duration": mach.duration,
                "start_hour": start_time,
                "end_hour": end_time,
                "day": (start_time // 24) + 1,
                "day_hour": start_time % 24,
                "total_energy": round(total_energy, 2),
                "solar_used": round(solar_used, 2),
                "grid_paid": round(paid_grid, 2),
                "solar_pct": round(solar_pct, 1),
            })

    # Sort allocations by start_hour
    allocations.sort(key=lambda x: (x["start_hour"], x["machine_id"]))
    return sol, allocations


def calculate_hourly_metrics(problem: Problem, allocations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Computes time-series vectors and aggregate metrics.
    """
    horizon = len(problem.productions)
    productions = [float(p) for p in problem.productions]
    
    machine_powers = [0.0] * horizon
    machine_labels = [[] for _ in range(horizon)]
    machine_ids = [[] for _ in range(horizon)]

    for alloc in allocations:
        m_id = alloc["machine_id"]
        power = alloc["power"]
        for t in range(alloc["start_hour"], alloc["end_hour"]):
            if t < horizon:
                machine_powers[t] += power
                machine_labels[t].append(f"M{m_id} ({power} kW)")
                machine_ids[t].append(m_id)

    solar_consumed = [min(productions[t], machine_powers[t]) for t in range(horizon)]
    solar_surplus = [max(0.0, productions[t] - machine_powers[t]) for t in range(horizon)]
    grid_deficit = [max(0.0, machine_powers[t] - productions[t]) for t in range(horizon)]

    total_solar_prod = sum(productions)
    total_machine_energy = sum(machine_powers)
    total_solar_used = sum(solar_consumed)
    total_grid_paid = sum(grid_deficit)
    
    self_sufficiency = (total_solar_used / total_machine_energy * 100.0) if total_machine_energy > 0 else 100.0
    solar_utilization = (total_solar_used / total_solar_prod * 100.0) if total_solar_prod > 0 else 0.0

    return {
        "horizon": horizon,
        "productions": productions,
        "machine_powers": machine_powers,
        "machine_labels": [", ".join(labels) if labels else "Idle" for labels in machine_labels],
        "machine_ids": machine_ids,
        "solar_consumed": [round(x, 2) for x in solar_consumed],
        "solar_surplus": [round(x, 2) for x in solar_surplus],
        "grid_deficit": [round(x, 2) for x in grid_deficit],
        "total_solar_prod": round(total_solar_prod, 2),
        "total_machine_energy": round(total_machine_energy, 2),
        "total_solar_used": round(total_solar_used, 2),
        "total_grid_paid": round(total_grid_paid, 2),
        "self_sufficiency": round(self_sufficiency, 1),
        "solar_utilization": round(solar_utilization, 1),
    }


def render_terminal_view(problem: Problem, sol: Solution, allocations: List[Dict[str, Any]], metrics: Dict[str, Any]):
    """
    Renders an informative, color-formatted terminal schedule.
    """
    c_blue = "\033[94m"
    c_green = "\033[92m"
    c_yellow = "\033[93m"
    c_red = "\033[91m"
    c_bold = "\033[1m"
    c_dim = "\033[2m"
    c_reset = "\033[0m"

    print("\n" + "=" * 80)
    print(f"{c_bold}  ENERGY OPTIMIZATION SCHEDULE RECOMMENDATION{c_reset}")
    print("=" * 80)

    # Summary KPIs
    print(f"{c_bold}Summary Statistics:{c_reset}")
    print(f"  • Total Solar Production : {c_yellow}{metrics['total_solar_prod']} kWh{c_reset}")
    print(f"  • Machine Energy Demand  : {c_blue}{metrics['total_machine_energy']} kWh{c_reset}")
    print(f"  • Solar Energy Consumed  : {c_green}{metrics['total_solar_used']} kWh ({metrics['self_sufficiency']}% self-sufficient){c_reset}")
    print(f"  • Paid Grid Energy (Cost): {c_red if metrics['total_grid_paid'] > 0 else c_green}{metrics['total_grid_paid']} kWh{c_reset}")
    print(f"  • Feasibility            : {'Feasible (All requirements met)' if sol.is_feasible() else 'Infeasible'}")
    print("-" * 80)

    # Machine schedule breakdown
    print(f"{c_bold}Machine Allocations:{c_reset}")
    print(f" {'Machine':<8} | {'Power':<7} | {'Duration':<9} | {'Run #':<6} | {'Start (H)':<10} | {'Day : Hour':<12} | {'Solar Cov %':<12}")
    print("-" * 80)
    for a in allocations:
        cov_color = c_green if a["solar_pct"] >= 99.9 else (c_yellow if a["solar_pct"] >= 50 else c_red)
        day_str = f"Day {a['day']} : {a['day_hour']:02d}:00"
        print(f" M{a['machine_id']:<7} | {a['power']:<5.1f}kW | {a['duration']:<7}h | #{a['activation_index']:<5} | H{a['start_hour']:<8} | {day_str:<12} | {cov_color}{a['solar_pct']:>5.1f}%{c_reset}")

    print("-" * 80)
    print(f"{c_bold}7-Day Hourly Schedule Heatmap (Solar Prod [kW] & Machine Allocated):{c_reset}")
    print(f"{c_dim}Format: [P:Solar kW | M:Machine]{c_reset}")

    horizon = metrics["horizon"]
    days = (horizon + 23) // 24

    for day in range(days):
        start_h = day * 24
        end_h = min(horizon, start_h + 24)
        print(f"\n{c_bold}Day {day + 1}{c_reset} (Hours {start_h:03d} - {end_h-1:03d}):")
        
        # Header row of hours 00..23
        hour_labels = "".join([f"{h%24:3d}" for h in range(start_h, end_h)])
        print(f"  Hour  : {hour_labels}")

        # Solar production row
        prod_row = []
        for h in range(start_h, end_h):
            val = int(metrics["productions"][h])
            prod_row.append(f"{val:3d}")
        print(f"  Solar : {c_yellow}{''.join(prod_row)}{c_reset}")

        # Machine allocation row
        mach_row = []
        for h in range(start_h, end_h):
            machs = metrics["machine_ids"][h]
            if machs:
                mach_row.append(f" M{machs[0]}")
            else:
                mach_row.append("  .")
        print(f"  Mach  : {c_green}{''.join(mach_row)}{c_reset}")

    print("=" * 80 + "\n")


def generate_html_dashboard(
    problem: Problem,
    sol: Solution,
    allocations: List[Dict[str, Any]],
    metrics: Dict[str, Any],
    source_name: str = "Input Schedule",
) -> str:
    """
    Builds a standalone, responsive, interactive HTML dashboard.
    Zero external dependencies needed (pure HTML5 + SVG + JS + CSS).
    """
    # Palette for machines
    palette = [
        "#3B82F6", "#10B981", "#8B5CF6", "#F59E0B", "#EC4899", 
        "#06B6D4", "#6366F1", "#14B8A6", "#F97316", "#84CC16",
        "#E11D48", "#0EA5E9", "#A855F7", "#D97706", "#475569"
    ]
    
    machines_info = []
    for idx, m in enumerate(problem.machines):
        color = palette[idx % len(palette)]
        allocated_times = len(sol.positions.get(idx, []))
        machines_info.append({
            "id": idx,
            "power": m.power,
            "duration": m.duration,
            "required_times": m.times,
            "scheduled_times": allocated_times,
            "color": color,
            "runs": sol.positions.get(idx, [])
        })

    json_data = json.dumps({
        "source": source_name,
        "metrics": metrics,
        "allocations": allocations,
        "machines": machines_info,
        "palette": palette,
        "is_feasible": sol.is_feasible(),
        "objective_cost": sol.cost,
    })

    html_template = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Schedule Optimization Dashboard - {source_name}</title>
  <style>
    :root {{
      --bg: #0F172A;
      --card-bg: #1E293B;
      --card-border: #334155;
      --text: #F8FAFC;
      --text-muted: #94A3B8;
      --solar: #F59E0B;
      --solar-fill: rgba(245, 158, 11, 0.25);
      --machine-used: #10B981;
      --grid-paid: #EF4444;
      --accent: #38BDF8;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
    body {{ background: var(--bg); color: var(--text); padding: 24px; min-height: 100vh; }}
    .container {{ max-width: 1400px; margin: 0 auto; display: flex; flex-direction: column; gap: 20px; }}
    
    /* Header */
    header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--card-border); padding-bottom: 16px; flex-wrap: wrap; gap: 12px; }}
    h1 {{ font-size: 24px; font-weight: 700; display: flex; align-items: center; gap: 10px; }}
    .badge {{ font-size: 13px; font-weight: 600; padding: 4px 10px; border-radius: 999px; background: rgba(16, 185, 129, 0.2); color: #34D399; border: 1px solid #059669; }}
    .badge.infeasible {{ background: rgba(239, 68, 68, 0.2); color: #F87171; border-color: #DC2626; }}
    .subtext {{ color: var(--text-muted); font-size: 14px; margin-top: 4px; }}

    /* KPI Cards */
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; }}
    .card {{ background: var(--card-bg); border: 1px solid var(--card-border); border-radius: 12px; padding: 16px; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.2); }}
    .kpi-label {{ color: var(--text-muted); font-size: 13px; font-weight: 500; margin-bottom: 6px; }}
    .kpi-val {{ font-size: 26px; font-weight: 700; }}
    .kpi-sub {{ font-size: 12px; color: var(--text-muted); margin-top: 4px; }}
    .text-solar {{ color: var(--solar); }}
    .text-green {{ color: #10B981; }}
    .text-blue {{ color: #38BDF8; }}
    .text-red {{ color: #EF4444; }}

    /* Button and Drag-Drop */
    .btn-upload {{
      background: #2563EB;
      color: #FFFFFF;
      padding: 7px 14px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      border: 1px solid #3B82F6;
      transition: all 0.2s;
      box-shadow: 0 2px 4px rgba(0,0,0,0.25);
    }}
    .btn-upload:hover {{ background: #1D4ED8; transform: translateY(-1px); }}
    .drop-overlay {{
      display: none; position: fixed; inset: 0; background: rgba(15, 23, 42, 0.88);
      border: 3px dashed #38BDF8; z-index: 9999; justify-content: center; align-items: center;
      flex-direction: column; color: #38BDF8; font-size: 24px; font-weight: 700; pointer-events: none;
      backdrop-filter: blur(4px);
    }}
    .drop-overlay.active {{ display: flex; }}

    /* Day Filter Tabs */
    .filter-bar {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; background: var(--card-bg); padding: 10px 14px; border-radius: 10px; border: 1px solid var(--card-border); }}
    .filter-label {{ font-size: 13px; font-weight: 600; color: var(--text-muted); margin-right: 6px; }}
    .tab-btn {{ background: transparent; border: 1px solid var(--card-border); color: var(--text-muted); padding: 6px 14px; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 600; transition: all 0.2s; }}
    .tab-btn:hover {{ background: rgba(255, 255, 255, 0.05); color: var(--text); }}
    .tab-btn.active {{ background: #3B82F6; color: #FFFFFF; border-color: #3B82F6; }}

    /* Charts Container */
    .chart-container {{ background: var(--card-bg); border: 1px solid var(--card-border); border-radius: 12px; padding: 20px; position: relative; }}
    .chart-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }}
    .chart-title {{ font-size: 16px; font-weight: 600; }}
    .legend {{ display: flex; gap: 16px; font-size: 12px; align-items: center; flex-wrap: wrap; }}
    .legend-item {{ display: flex; align-items: center; gap: 6px; }}
    .legend-swatch {{ width: 12px; height: 12px; border-radius: 3px; display: inline-block; }}

    /* SVG Canvas Area */
    .canvas-wrap {{ width: 100%; height: 320px; position: relative; }}
    svg.chart-svg {{ width: 100%; height: 100%; overflow: visible; }}

    /* Tooltip */
    .tooltip {{
      position: absolute; display: none; background: #0F172A; border: 1px solid #475569;
      padding: 10px 14px; border-radius: 8px; font-size: 12px; pointer-events: none;
      box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.5); z-index: 100; min-width: 180px;
    }}
    .tooltip-title {{ font-weight: 700; color: #F8FAFC; margin-bottom: 6px; border-bottom: 1px solid #334155; padding-bottom: 4px; }}
    .tooltip-row {{ display: flex; justify-content: space-between; margin: 3px 0; color: #CBD5E1; }}
    .tooltip-val {{ font-weight: 600; }}

    /* Gantt Schedule Chart */
    .gantt-wrap {{ width: 100%; overflow-x: auto; margin-top: 10px; }}
    .gantt-svg {{ width: 100%; min-width: 900px; height: 260px; }}

    /* Tables */
    .table-responsive {{ overflow-x: auto; margin-top: 10px; }}
    table {{ width: 100%; border-collapse: collapse; text-align: left; font-size: 13px; }}
    th {{ background: #0F172A; color: var(--text-muted); font-weight: 600; padding: 10px 12px; border-bottom: 1px solid var(--card-border); }}
    td {{ padding: 10px 12px; border-bottom: 1px solid #334155; }}
    tr:hover td {{ background: rgba(255, 255, 255, 0.02); }}
    .badge-pill {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="container">
    <!-- Header -->
    <header>
      <div>
        <h1>
          <span>⚡ Production & Machine Allocation Schedule</span>
          <span class="badge" id="feasibility-badge">Feasible</span>
        </h1>
        <p class="subtext">Instance: <strong id="source-name"></strong> • Horizon: <span id="horizon-info"></span> hours</p>
      </div>
      <div style="display: flex; align-items: center; gap: 14px; flex-wrap: wrap;">
        <label class="btn-upload" title="Upload any .in input file to re-calculate schedule dynamically in the browser">
          📂 Load .in File
          <input type="file" id="file-input" accept=".in,.txt" style="display: none;">
        </label>
        <div>
          <span style="font-size: 13px; color: var(--text-muted);">Objective Cost (Paid Grid Power):</span>
          <span style="font-size: 20px; font-weight: 700; margin-left: 6px;" class="text-green" id="kpi-cost">0.00</span>
        </div>
      </div>
    </header>

    <!-- KPI Cards -->
    <div class="kpi-grid">
      <div class="card">
        <div class="kpi-label">Solar Produced</div>
        <div class="kpi-val text-solar" id="kpi-solar-prod">0.0 kWh</div>
        <div class="kpi-sub">Total available from PV panels</div>
      </div>
      <div class="card">
        <div class="kpi-label">Machine Energy Demand</div>
        <div class="kpi-val text-blue" id="kpi-machine-demand">0.0 kWh</div>
        <div class="kpi-sub">Total required by scheduled runs</div>
      </div>
      <div class="card">
        <div class="kpi-label">Solar Consumed by Machines</div>
        <div class="kpi-val text-green" id="kpi-solar-used">0.0 kWh</div>
        <div class="kpi-sub" id="kpi-self-sufficiency">100% self-sufficient</div>
      </div>
      <div class="card">
        <div class="kpi-label">Paid Grid Deficit</div>
        <div class="kpi-val text-red" id="kpi-grid-paid">0.0 kWh</div>
        <div class="kpi-sub">Energy bought from the grid</div>
      </div>
    </div>

    <!-- Filter Bar -->
    <div class="filter-bar">
      <span class="filter-label">Filter View:</span>
      <div id="day-buttons" style="display: flex; gap: 6px; flex-wrap: wrap;"></div>
    </div>

    <!-- Power & Production Curve Chart -->
    <div class="chart-container">
      <div class="chart-header">
        <div class="chart-title">Solar Production Profile vs. Scheduled Machine Demand</div>
        <div class="legend">
          <div class="legend-item"><span class="legend-swatch" style="background: var(--solar);"></span> Solar Production (kW)</div>
          <div class="legend-item"><span class="legend-swatch" style="background: var(--machine-used);"></span> Solar-Covered Demand</div>
          <div class="legend-item"><span class="legend-swatch" style="background: var(--grid-paid);"></span> Grid Deficit (Cost)</div>
        </div>
      </div>
      <div class="canvas-wrap" id="power-chart-wrap">
        <svg id="power-svg" class="chart-svg"></svg>
        <div class="tooltip" id="chart-tooltip"></div>
      </div>
    </div>

    <!-- Gantt Schedule Timeline -->
    <div class="chart-container">
      <div class="chart-header">
        <div class="chart-title">Machine Allocation Timeline (Gantt Schedule)</div>
        <div class="legend" id="machine-legend"></div>
      </div>
      <div class="gantt-wrap">
        <svg id="gantt-svg" class="gantt-svg"></svg>
      </div>
    </div>

    <!-- Allocation Details Table -->
    <div class="card">
      <div class="chart-title" style="margin-bottom: 12px;">Detailed Allocation Log</div>
      <div class="table-responsive">
        <table id="allocations-table">
          <thead>
            <tr>
              <th>Machine</th>
              <th>Run</th>
              <th>Start Slot</th>
              <th>Day & Time</th>
              <th>Duration</th>
              <th>Power (kW)</th>
              <th>Energy (kWh)</th>
              <th>Solar Coverage</th>
              <th>Grid Deficit</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    </div>
  </div>

  <script>
    let data = {json_data};
    let selectedDay = 0; // 0 = All Days, 1..7 = Day 1..7

    function initDashboard(newData) {{
      if (newData) data = newData;
      selectedDay = 0;

      // Update Header & KPIs
      document.getElementById("source-name").textContent = data.source;
      document.getElementById("horizon-info").textContent = data.metrics.horizon;
      document.getElementById("kpi-solar-prod").textContent = data.metrics.total_solar_prod + " kWh";
      document.getElementById("kpi-machine-demand").textContent = data.metrics.total_machine_energy + " kWh";
      document.getElementById("kpi-solar-used").textContent = data.metrics.total_solar_used + " kWh";
      document.getElementById("kpi-grid-paid").textContent = data.metrics.total_grid_paid + " kWh";
      document.getElementById("kpi-self-sufficiency").textContent = data.metrics.self_sufficiency + "% self-sufficiency";
      
      const costElem = document.getElementById("kpi-cost");
      costElem.textContent = data.objective_cost.toFixed(2);
      costElem.className = data.objective_cost > 0 ? "text-red" : "text-green";

      const badge = document.getElementById("feasibility-badge");
      if (data.is_feasible) {{
        badge.textContent = "Feasible";
        badge.className = "badge";
      }} else {{
        badge.textContent = "Infeasible";
        badge.className = "badge infeasible";
      }}

      // Setup Day Buttons
      const totalDays = Math.ceil(data.metrics.horizon / 24);
      const dayBtnContainer = document.getElementById("day-buttons");
      dayBtnContainer.innerHTML = "";
      
      const allBtn = document.createElement("button");
      allBtn.className = "tab-btn active";
      allBtn.textContent = "All Days (" + totalDays + "d)";
      allBtn.onclick = () => setDayFilter(0, allBtn);
      dayBtnContainer.appendChild(allBtn);

      for (let d = 1; d <= totalDays; d++) {{
        const btn = document.createElement("button");
        btn.className = "tab-btn";
        btn.textContent = "Day " + d;
        btn.onclick = () => setDayFilter(d, btn);
        dayBtnContainer.appendChild(btn);
      }}

      // Setup Machine Legend
      const machineLegend = document.getElementById("machine-legend");
      machineLegend.innerHTML = "";
      data.machines.forEach(m => {{
        const item = document.createElement("div");
        item.className = "legend-item";
        item.innerHTML = `<span class="legend-swatch" style="background:${{m.color}}"></span> M${{m.id}} (${{m.power}}kW, ${{m.duration}}h)`;
        machineLegend.appendChild(item);
      }});

      // Populate Table
      const tbody = document.querySelector("#allocations-table tbody");
      tbody.innerHTML = "";
      data.allocations.forEach(a => {{
        const tr = document.createElement("tr");
        const mInfo = data.machines.find(m => m.id === a.machine_id) || {{ color: "#FFFFFF" }};
        const covBadge = a.solar_pct >= 99.9
          ? `<span class="badge-pill" style="background: rgba(16,185,129,0.2); color: #34D399;">100% Solar</span>`
          : `<span class="badge-pill" style="background: rgba(239,68,68,0.2); color: #F87171;">${{a.solar_pct}}% Solar</span>`;

        tr.innerHTML = `
          <td><strong style="color: ${{mInfo.color}}">M${{a.machine_id}}</strong></td>
          <td>#${{a.activation_index}}</td>
          <td>Hour ${{a.start_hour}}</td>
          <td>Day ${{a.day}}, ${{String(a.day_hour).padStart(2, '0')}}:00</td>
          <td>${{a.duration}} hrs</td>
          <td>${{a.power.toFixed(1)}} kW</td>
          <td>${{a.total_energy}} kWh</td>
          <td>${{covBadge}}</td>
          <td>${{a.grid_paid > 0 ? a.grid_paid + ' kWh' : '-'}}</td>
        `;
        tbody.appendChild(tr);
      }});

      renderPowerChart();
      renderGanttChart();
    }}

    function setDayFilter(day, btnElem) {{
      selectedDay = day;
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      btnElem.classList.add("active");
      renderPowerChart();
      renderGanttChart();
    }}

    // Power & Solar SVG Chart Renderer
    function renderPowerChart() {{
      const svg = document.getElementById("power-svg");
      svg.innerHTML = "";
      const wrap = document.getElementById("power-chart-wrap");
      const width = wrap.clientWidth;
      const height = wrap.clientHeight;
      const padding = {{ top: 20, right: 30, bottom: 40, left: 55 }};

      const plotWidth = width - padding.left - padding.right;
      const plotHeight = height - padding.top - padding.bottom;

      let startH = 0;
      let endH = data.metrics.horizon;
      if (selectedDay > 0) {{
        startH = (selectedDay - 1) * 24;
        endH = Math.min(data.metrics.horizon, startH + 24);
      }}
      const numHours = endH - startH;
      const totalDays = Math.ceil(data.metrics.horizon / 24);

      // Find max power for scaling
      let maxVal = 10;
      for (let t = startH; t < endH; t++) {{
        if (data.metrics.productions[t] > maxVal) maxVal = data.metrics.productions[t];
        if (data.metrics.machine_powers[t] > maxVal) maxVal = data.metrics.machine_powers[t];
      }}
      maxVal = Math.ceil(maxVal * 1.15);

      const xScale = (h) => padding.left + ((h - startH) / numHours) * plotWidth;
      const yScale = (v) => padding.top + plotHeight - (v / maxVal) * plotHeight;
      const slotWidth = plotWidth / numHours;

      // Draw Grid Lines & Y-Axis Labels
      const yTicks = 5;
      for (let i = 0; i <= yTicks; i++) {{
        const v = (maxVal / yTicks) * i;
        const y = yScale(v);
        
        const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
        line.setAttribute("x1", padding.left);
        line.setAttribute("x2", width - padding.right);
        line.setAttribute("y1", y);
        line.setAttribute("y2", y);
        line.setAttribute("stroke", "#334155");
        line.setAttribute("stroke-dasharray", "3,3");
        svg.appendChild(line);

        const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
        text.setAttribute("x", padding.left - 10);
        text.setAttribute("y", y + 4);
        text.setAttribute("fill", "#94A3B8");
        text.setAttribute("font-size", "11px");
        text.setAttribute("text-anchor", "end");
        text.textContent = v.toFixed(0) + " kW";
        svg.appendChild(text);
      }}

      // Draw Machine Demand Bars (Step / Stack)
      for (let t = startH; t < endH; t++) {{
        const mPower = data.metrics.machine_powers[t];
        const prod = data.metrics.productions[t];
        const x = xScale(t);
        
        if (mPower > 0) {{
          const covered = Math.min(mPower, prod);
          const deficit = Math.max(0, mPower - prod);

          // Covered bar
          if (covered > 0) {{
            const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
            rect.setAttribute("x", x + 1);
            rect.setAttribute("y", yScale(covered));
            rect.setAttribute("width", Math.max(1, slotWidth - 2));
            rect.setAttribute("height", yScale(0) - yScale(covered));
            rect.setAttribute("fill", "#10B981");
            rect.setAttribute("opacity", "0.85");
            svg.appendChild(rect);
          }}
          // Deficit bar
          if (deficit > 0) {{
            const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
            rect.setAttribute("x", x + 1);
            rect.setAttribute("y", yScale(covered + deficit));
            rect.setAttribute("width", Math.max(1, slotWidth - 2));
            rect.setAttribute("height", yScale(covered) - yScale(covered + deficit));
            rect.setAttribute("fill", "#EF4444");
            rect.setAttribute("opacity", "0.9");
            svg.appendChild(rect);
          }}
        }}
      }}

      // Draw Solar Production Area & Line
      let areaPathD = `M ${{xScale(startH)}},${{yScale(0)}}`;
      let linePathD = `M ${{xScale(startH) + slotWidth/2}},${{yScale(data.metrics.productions[startH])}}`;

      for (let t = startH; t < endH; t++) {{
        const xCenter = xScale(t) + slotWidth / 2;
        const yVal = yScale(data.metrics.productions[t]);
        areaPathD += ` L ${{xScale(t)}},${{yVal}} L ${{xScale(t) + slotWidth}},${{yVal}}`;
        linePathD += ` L ${{xCenter}},${{yVal}}`;
      }}
      areaPathD += ` L ${{xScale(endH)}},${{yScale(0)}} Z`;

      const area = document.createElementNS("http://www.w3.org/2000/svg", "path");
      area.setAttribute("d", areaPathD);
      area.setAttribute("fill", "rgba(245, 158, 11, 0.2)");
      svg.appendChild(area);

      const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
      line.setAttribute("d", linePathD);
      line.setAttribute("fill", "none");
      line.setAttribute("stroke", "#F59E0B");
      line.setAttribute("stroke-width", "2.5");
      svg.appendChild(line);

      // X-Axis Labels & Vertical Day Dividers
      const step = numHours <= 24 ? 2 : (numHours <= 72 ? 6 : 12);
      for (let t = startH; t < endH; t += step) {{
        const x = xScale(t) + slotWidth / 2;
        const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
        text.setAttribute("x", x);
        text.setAttribute("y", height - padding.bottom + 18);
        text.setAttribute("fill", "#94A3B8");
        text.setAttribute("font-size", "11px");
        text.setAttribute("text-anchor", "middle");
        text.textContent = numHours <= 24 ? (t % 24) + ":00" : "H" + t;
        svg.appendChild(text);
      }}

      // Day divider lines for multi-day view
      if (numHours > 24) {{
        for (let d = 1; d <= totalDays; d++) {{
          const hour = d * 24;
          if (hour > startH && hour < endH) {{
            const x = xScale(hour);
            const divLine = document.createElementNS("http://www.w3.org/2000/svg", "line");
            divLine.setAttribute("x1", x);
            divLine.setAttribute("x2", x);
            divLine.setAttribute("y1", padding.top);
            divLine.setAttribute("y2", height - padding.bottom);
            divLine.setAttribute("stroke", "#475569");
            divLine.setAttribute("stroke-width", "1.5");
            divLine.setAttribute("stroke-dasharray", "4,4");
            svg.appendChild(divLine);

            const dLabel = document.createElementNS("http://www.w3.org/2000/svg", "text");
            dLabel.setAttribute("x", x + 5);
            dLabel.setAttribute("y", padding.top + 14);
            dLabel.setAttribute("fill", "#CBD5E1");
            dLabel.setAttribute("font-size", "11px");
            dLabel.setAttribute("font-weight", "600");
            dLabel.textContent = "Day " + (d + 1);
            svg.appendChild(dLabel);
          }}
        }}
      }}

      // Interactive Cursor & Hover Tooltip
      const tooltip = document.getElementById("chart-tooltip");
      const cursor = document.createElementNS("http://www.w3.org/2000/svg", "line");
      cursor.setAttribute("stroke", "#FFFFFF");
      cursor.setAttribute("stroke-width", "1");
      cursor.setAttribute("stroke-dasharray", "2,2");
      cursor.style.display = "none";
      svg.appendChild(cursor);

      svg.onmousemove = (e) => {{
        const rect = svg.getBoundingClientRect();
        const mouseX = e.clientX - rect.left;
        if (mouseX >= padding.left && mouseX <= width - padding.right) {{
          const relX = mouseX - padding.left;
          const slot = Math.floor((relX / plotWidth) * numHours) + startH;
          if (slot >= startH && slot < endH) {{
            const curX = xScale(slot) + slotWidth / 2;
            cursor.setAttribute("x1", curX);
            cursor.setAttribute("x2", curX);
            cursor.setAttribute("y1", padding.top);
            cursor.setAttribute("y2", height - padding.bottom);
            cursor.style.display = "block";

            const pVal = data.metrics.productions[slot];
            const mVal = data.metrics.machine_powers[slot];
            const machText = data.metrics.machine_labels[slot];
            const cov = data.metrics.solar_consumed[slot];
            const def = data.metrics.grid_deficit[slot];
            const dayNum = Math.floor(slot / 24) + 1;
            const hourInDay = slot % 24;

            tooltip.style.display = "block";
            tooltip.style.left = Math.min(width - 200, mouseX + 15) + "px";
            tooltip.style.top = "30px";
            tooltip.innerHTML = `
              <div class="tooltip-title">Slot Hour ${{slot}} (Day ${{dayNum}}, ${{hourInDay}}:00)</div>
              <div class="tooltip-row"><span>Solar Prod:</span><span class="tooltip-val text-solar">${{pVal.toFixed(1)}} kW</span></div>
              <div class="tooltip-row"><span>Active Machine:</span><span class="tooltip-val">${{machText}}</span></div>
              <div class="tooltip-row"><span>Demand:</span><span class="tooltip-val text-blue">${{mVal.toFixed(1)}} kW</span></div>
              <div class="tooltip-row"><span>Solar Used:</span><span class="tooltip-val text-green">${{cov.toFixed(1)}} kW</span></div>
              ${{def > 0 ? `<div class="tooltip-row"><span>Grid Paid:</span><span class="tooltip-val text-red">${{def.toFixed(1)}} kW</span></div>` : ''}}
            `;
          }}
        }}
      }};

      svg.onmouseleave = () => {{
        cursor.style.display = "none";
        tooltip.style.display = "none";
      }};
    }}

    // Gantt Schedule Timeline Renderer
    function renderGanttChart() {{
      const svg = document.getElementById("gantt-svg");
      svg.innerHTML = "";
      const width = svg.parentElement.clientWidth;
      const padding = {{ top: 30, right: 30, bottom: 30, left: 75 }};

      const numMachines = data.machines.length;
      const rowHeight = 28;
      const height = padding.top + padding.bottom + numMachines * rowHeight;
      svg.setAttribute("height", height);

      const plotWidth = width - padding.left - padding.right;

      let startH = 0;
      let endH = data.metrics.horizon;
      if (selectedDay > 0) {{
        startH = (selectedDay - 1) * 24;
        endH = Math.min(data.metrics.horizon, startH + 24);
      }}
      const numHours = endH - startH;
      const totalDays = Math.ceil(data.metrics.horizon / 24);
      const xScale = (h) => padding.left + ((h - startH) / numHours) * plotWidth;

      // Draw Rows for each machine
      data.machines.forEach((m, idx) => {{
        const y = padding.top + idx * rowHeight;
        
        // Row background
        const rowBg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        rowBg.setAttribute("x", padding.left);
        rowBg.setAttribute("y", y);
        rowBg.setAttribute("width", plotWidth);
        rowBg.setAttribute("height", rowHeight - 4);
        rowBg.setAttribute("fill", idx % 2 === 0 ? "rgba(255,255,255,0.02)" : "transparent");
        rowBg.setAttribute("rx", "4");
        svg.appendChild(rowBg);

        // Machine Label
        const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
        label.setAttribute("x", padding.left - 12);
        label.setAttribute("y", y + rowHeight / 2 + 1);
        label.setAttribute("fill", m.color);
        label.setAttribute("font-size", "12px");
        label.setAttribute("font-weight", "700");
        label.setAttribute("text-anchor", "end");
        label.textContent = `M${{m.id}}`;
        svg.appendChild(label);
      }});

      // Draw Grid lines for hours / days
      const step = numHours <= 24 ? 2 : 24;
      for (let t = startH; t <= endH; t += step) {{
        const x = xScale(t);
        const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
        line.setAttribute("x1", x);
        line.setAttribute("x2", x);
        line.setAttribute("y1", padding.top - 10);
        line.setAttribute("y2", height - padding.bottom);
        line.setAttribute("stroke", t % 24 === 0 ? "#475569" : "#334155");
        line.setAttribute("stroke-width", t % 24 === 0 ? "1.5" : "0.5");
        svg.appendChild(line);

        const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
        text.setAttribute("x", x);
        text.setAttribute("y", padding.top - 14);
        text.setAttribute("fill", "#94A3B8");
        text.setAttribute("font-size", "10px");
        text.setAttribute("text-anchor", "middle");
        text.textContent = numHours <= 24 ? (t % 24) + ":00" : "D" + (Math.floor(t / 24) + 1);
        svg.appendChild(text);
      }}

      // Draw Allocation Blocks
      data.allocations.forEach(a => {{
        if (a.end_hour <= startH || a.start_hour >= endH) return;

        const visStart = Math.max(startH, a.start_hour);
        const visEnd = Math.min(endH, a.end_hour);
        const x = xScale(visStart);
        const blockW = Math.max(4, xScale(visEnd) - x);
        const mIdx = data.machines.findIndex(m => m.id === a.machine_id);
        const y = padding.top + (mIdx >= 0 ? mIdx : a.machine_id) * rowHeight;
        const mInfo = data.machines.find(m => m.id === a.machine_id) || {{ color: "#3B82F6" }};

        const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
        
        const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        rect.setAttribute("x", x + 1);
        rect.setAttribute("y", y + 2);
        rect.setAttribute("width", blockW - 2);
        rect.setAttribute("height", rowHeight - 8);
        rect.setAttribute("fill", mInfo.color);
        rect.setAttribute("rx", "4");
        rect.setAttribute("stroke", a.solar_pct >= 99.9 ? "#34D399" : "#EF4444");
        rect.setAttribute("stroke-width", "1.5");
        g.appendChild(rect);

        if (blockW > 28) {{
          const txt = document.createElementNS("http://www.w3.org/2000/svg", "text");
          txt.setAttribute("x", x + blockW / 2);
          txt.setAttribute("y", y + rowHeight / 2);
          txt.setAttribute("fill", "#FFFFFF");
          txt.setAttribute("font-size", "10px");
          txt.setAttribute("font-weight", "700");
          txt.setAttribute("text-anchor", "middle");
          txt.textContent = `${{a.power}}kW`;
          g.appendChild(txt);
        }}

        // Tooltip title element for browser native hover
        const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
        title.textContent = `M${{a.machine_id}} (Run #${{a.activation_index}})\\nStart: Hour ${{a.start_hour}} (Day ${{a.day}}, ${{a.day_hour}}:00)\\nDuration: ${{a.duration}}h\\nPower: ${{a.power}} kW\\nSolar Coverage: ${{a.solar_pct}}%`;
        g.appendChild(title);

        svg.appendChild(g);
      }});
    }}

    // In-browser Parser & Greedy Schedule Optimizer for dynamic file loading
    function parseAndSolveInFile(content, filename) {{
      const lines = content.split(/\\r?\\n/).map(l => l.trim()).filter(l => l.length > 0 && !l.startsWith("#"));
      if (lines.length === 0) throw new Error("Input file is empty");

      const productions = lines[0].split(/\\s+/).map(Number).filter(n => !isNaN(n));
      if (productions.length === 0) throw new Error("Line 1 must contain solar production numbers");
      const horizon = productions.length;

      const machines = [];
      for (let i = 1; i < lines.length; i++) {{
        const parts = lines[i].split(/\\s+/).map(Number).filter(n => !isNaN(n));
        if (parts.length >= 2) {{
          const power = parts[0];
          const duration = Math.round(parts[1]);
          const times = parts.length >= 3 ? Math.round(parts[2]) : 1;
          machines.push({{
            id: machines.length,
            power: power,
            duration: duration,
            times: times
          }});
        }}
      }}

      const palette = [
        "#3B82F6", "#10B981", "#8B5CF6", "#F59E0B", "#EC4899", 
        "#06B6D4", "#6366F1", "#14B8A6", "#F97316", "#84CC16",
        "#E11D48", "#0EA5E9", "#A855F7", "#D97706", "#475569"
      ];

      // Greedy Construction
      const occupation = new Array(horizon).fill(false);
      const positions = {{}};
      machines.forEach(m => positions[m.id] = []);
      let totalCost = 0.0;

      while (true) {{
        let bestMove = null;
        let bestIncr = Infinity;

        for (let mIdx = 0; mIdx < machines.length; mIdx++) {{
          const m = machines[mIdx];
          if (positions[m.id].length >= m.times) continue;

          const dur = m.duration;
          for (let t = 0; t <= horizon - dur; t++) {{
            let overlap = false;
            for (let off = 0; off < dur; off++) {{
              if (occupation[t + off]) {{
                overlap = true;
                break;
              }}
            }}
            if (overlap) continue;

            let cost = 0.0;
            for (let off = 0; off < dur; off++) {{
              const slot = t + off;
              cost += Math.max(0.0, m.power - productions[slot]);
            }}

            if (cost < bestIncr) {{
              bestIncr = cost;
              bestMove = {{ machine_idx: m.id, start_time: t, duration: dur, power: m.power, increment: cost }};
              if (cost === 0.0) break;
            }}
          }}
          if (bestIncr === 0.0 && bestMove) break;
        }}

        if (!bestMove) break;

        positions[bestMove.machine_idx].push(bestMove.start_time);
        for (let off = 0; off < bestMove.duration; off++) {{
          occupation[bestMove.start_time + off] = true;
        }}
        totalCost += bestMove.increment;
      }}

      const isFeasible = machines.every(m => positions[m.id].length === m.times);

      // Allocations
      const allocations = [];
      for (let mIdx = 0; mIdx < machines.length; mIdx++) {{
        const mach = machines[mIdx];
        const starts = positions[mach.id].slice().sort((a, b) => a - b);
        starts.forEach((st, actIdx) => {{
          const endH = st + mach.duration;
          let paidGrid = 0.0;
          let solarUsed = 0.0;
          for (let t = st; t < endH; t++) {{
            const prod = t < horizon ? productions[t] : 0.0;
            paidGrid += Math.max(0.0, mach.power - prod);
            solarUsed += Math.min(mach.power, prod);
          }}
          const totalEnergy = mach.power * mach.duration;
          const solarPct = totalEnergy > 0 ? (solarUsed / totalEnergy * 100.0) : 100.0;

          allocations.push({{
            machine_id: mach.id,
            activation_index: actIdx + 1,
            power: mach.power,
            duration: mach.duration,
            start_hour: st,
            end_hour: endH,
            day: Math.floor(st / 24) + 1,
            day_hour: st % 24,
            total_energy: Math.round(totalEnergy * 100) / 100,
            solar_used: Math.round(solarUsed * 100) / 100,
            grid_paid: Math.round(paidGrid * 100) / 100,
            solar_pct: Math.round(solarPct * 10) / 10
          }});
        }});
      }}
      allocations.sort((a, b) => a.start_hour !== b.start_hour ? a.start_hour - b.start_hour : a.machine_id - b.machine_id);

      // Hourly Metrics
      const machinePowers = new Array(horizon).fill(0.0);
      const machineLabels = Array.from({{ length: horizon }}, () => []);
      const machineIds = Array.from({{ length: horizon }}, () => []);

      allocations.forEach(a => {{
        for (let t = a.start_hour; t < a.end_hour; t++) {{
          if (t < horizon) {{
            machinePowers[t] += a.power;
            machineLabels[t].push(`M${{a.machine_id}} (${{a.power.toFixed(1)}} kW)`);
            machineIds[t].push(a.machine_id);
          }}
        }}
      }});

      const solarConsumed = [];
      const solarSurplus = [];
      const gridDeficit = [];
      for (let t = 0; t < horizon; t++) {{
        const prod = productions[t];
        const dem = machinePowers[t];
        solarConsumed.push(Math.round(Math.min(prod, dem) * 100) / 100);
        solarSurplus.push(Math.round(Math.max(0.0, prod - dem) * 100) / 100);
        gridDeficit.push(Math.round(Math.max(0.0, dem - prod) * 100) / 100);
      }}

      const totalSolarProd = productions.reduce((acc, v) => acc + v, 0);
      const totalMachineEnergy = machinePowers.reduce((acc, v) => acc + v, 0);
      const totalSolarUsed = solarConsumed.reduce((acc, v) => acc + v, 0);
      const totalGridPaid = gridDeficit.reduce((acc, v) => acc + v, 0);

      const selfSufficiency = totalMachineEnergy > 0 ? (totalSolarUsed / totalMachineEnergy * 100.0) : 100.0;
      const solarUtilization = totalSolarProd > 0 ? (totalSolarUsed / totalSolarProd * 100.0) : 0.0;

      const machinesInfo = machines.map((m, idx) => ({{
        id: m.id,
        power: m.power,
        duration: m.duration,
        required_times: m.times,
        scheduled_times: positions[m.id].length,
        color: palette[idx % palette.length],
        runs: positions[m.id]
      }}));

      return {{
        source: filename,
        metrics: {{
          horizon: horizon,
          productions: productions,
          machine_powers: machinePowers,
          machine_labels: machineLabels.map(lbls => lbls.length ? lbls.join(", ") : "Idle"),
          machine_ids: machineIds,
          solar_consumed: solarConsumed,
          solar_surplus: solarSurplus,
          grid_deficit: gridDeficit,
          total_solar_prod: Math.round(totalSolarProd * 100) / 100,
          total_machine_energy: Math.round(totalMachineEnergy * 100) / 100,
          total_solar_used: Math.round(totalSolarUsed * 100) / 100,
          total_grid_paid: Math.round(totalGridPaid * 100) / 100,
          self_sufficiency: Math.round(selfSufficiency * 10) / 10,
          solar_utilization: Math.round(solarUtilization * 10) / 10
        }},
        allocations: allocations,
        machines: machinesInfo,
        palette: palette,
        is_feasible: isFeasible,
        objective_cost: Math.round(totalCost * 100) / 100
      }};
    }}

    function handleLoadedFile(file) {{
      const reader = new FileReader();
      reader.onload = (e) => {{
        try {{
          const solved = parseAndSolveInFile(e.target.result, file.name);
          initDashboard(solved);
        }} catch (err) {{
          alert("Error parsing and solving input file: " + err.message);
        }}
      }};
      reader.readAsText(file);
    }}

    // File Input & Drag-and-Drop Event Listeners
    const fileInput = document.getElementById("file-input");
    fileInput.addEventListener("change", (e) => {{
      const file = e.target.files[0];
      if (file) handleLoadedFile(file);
    }});

    const dropOverlay = document.getElementById("drop-overlay");
    window.addEventListener("dragover", (e) => {{
      e.preventDefault();
      dropOverlay.classList.add("active");
    }});
    window.addEventListener("dragleave", (e) => {{
      if (e.relatedTarget === null) dropOverlay.classList.remove("active");
    }});
    window.addEventListener("drop", (e) => {{
      e.preventDefault();
      dropOverlay.classList.remove("active");
      if (e.dataTransfer && e.dataTransfer.files.length > 0) {{
        handleLoadedFile(e.dataTransfer.files[0]);
      }}
    }});

    // Initial Render & Resize listener
    window.addEventListener("resize", () => {{
      renderPowerChart();
      renderGanttChart();
    }});
    initDashboard();
  </script>
  <div class="drop-overlay" id="drop-overlay">
    <div>⚡ Drop any .in file here to optimize & visualize</div>
  </div>
</body>
</html>
"""
    return html_template


def main():
    parser = argparse.ArgumentParser(
        description="Visualize Solar Production and Machine Allocation Schedule."
    )
    parser.add_argument(
        "input_file",
        nargs="?",
        default=None,
        help="Path to problem instance input file (defaults to stdin if piped, else test_inputs/Autoinputs_1.in).",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Path to save interactive HTML file (default: <input_stem>_schedule.html).",
    )
    parser.add_argument(
        "--solver",
        choices=["greedy", "exact"],
        default="greedy",
        help="Solver algorithm to generate recommendation (default: greedy, matching schedule_opt.py).",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Automatically open the interactive HTML in the default web browser.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress terminal summary output.",
    )

    args = parser.parse_args()

    # Determine input stream
    if args.input_file is None:
        if not sys.stdin.isatty():
            file_obj = sys.stdin
            source_name = "Piped Input"
            input_path = None
        else:
            default_path = Path("test_inputs/Autoinputs_1.in")
            if default_path.exists():
                input_path = default_path
                file_obj = open(input_path, "r")
                source_name = input_path.name
            else:
                parser.print_help()
                sys.exit(1)
    else:
        input_path = Path(args.input_file)
        if not input_path.exists():
            print(f"Error: File '{args.input_file}' not found.", file=sys.stderr)
            sys.exit(1)
        file_obj = open(input_path, "r")
        source_name = input_path.name

    try:
        problem = Problem.from_textio(file_obj)
    finally:
        if file_obj is not sys.stdin:
            file_obj.close()

    if not problem.productions:
        print("Error: Empty productions in input.", file=sys.stderr)
        sys.exit(1)

    # Solve & extract schedule recommendations
    sol, allocations = solve_schedule(problem, solver_name=args.solver)
    metrics = calculate_hourly_metrics(problem, allocations)

    # Render terminal output unless --quiet
    if not args.quiet:
        render_terminal_view(problem, sol, allocations, metrics)

    # Determine output HTML path
    if args.output:
        out_path = Path(args.output)
    else:
        stem = input_path.stem if (input_path and input_path.exists()) else "schedule"
        out_path = Path(f"{stem}_visualization.html")

    # Generate HTML dashboard
    html_content = generate_html_dashboard(
        problem, sol, allocations, metrics, source_name=source_name
    )
    out_path.write_text(html_content, encoding="utf-8")
    print(f"✓ Interactive HTML visualization saved to: {out_path.resolve()}")

    if args.open:
        try:
            webbrowser.open(f"file://{out_path.resolve()}")
            print(f"✓ Opened {out_path.name} in browser.")
        except Exception as e:
            print(f"Note: Could not open browser automatically: {e}")


if __name__ == "__main__":
    main()
