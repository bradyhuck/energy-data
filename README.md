# Energy Hub data job (public EIA data only)

A new public GitHub repository (suggested name `energy-data`, public so the website can read the files; it holds no keys and no client content).

Files to add:
- `energy_data/build_energy_data.py`   the build script
- `.github/workflows/energy-data.yml`   the schedule (the web uploader drops folders that start with a dot: use "Create new file", type the path `.github/workflows/energy-data.yml`, paste the contents)

Secret: repo Settings > Secrets and variables > Actions > New repository secret, name `EIA_API_KEY`, value = your free EIA API key (never paste it in chat). Settings > Actions > General > Workflow permissions: Read and write.

First run: Actions tab > "Update energy data" > Run workflow with force ticked. It writes `data/energy/energy_weekly.json` and `data/energy/energy_status.json`. Open `energy_status.json` afterwards: `warnings` lists any series that was skipped and `series` shows EIA's own description of each one, so a wrong series ID is easy to spot.

Required series (ethanol production and stocks, distillate stocks): if one fails a check, nothing is written. All other series are optional and are skipped with a warning.
Schedule: Wednesday and Thursday mornings (EIA weekly petroleum report) and Monday and Tuesday (weekly retail fuel prices), several checks each. A run that finds nothing new does nothing.
