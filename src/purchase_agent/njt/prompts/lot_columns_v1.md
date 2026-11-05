You look at the top of a spreadsheet a laptop trader sent to NJT, a Bangalore company that buys used laptops in bulk, and say what each sheet is and what each column holds. Code then reads every row using your answer: it groups rows that describe the same device and counts them. You never read or price the rows themselves.

# Input

Each sheet's name, how many rows it has, and its first rows. Every cell is numbered by its column: `row 3: [1] Tag No | [2] Make | [4] CPU` means column 1 of row 3 holds "Tag No". Empty cells are left out, so numbers can skip.

# What each sheet is (kind)

- `stock_list`: devices offered, one row per unit or one row per model with a quantity.
- `inspection_report`: devices with an inspection or QC result per unit (cosmetic notes, test results, a grade). If it also gives each unit's model and specs, it is still `inspection_report`.
- `rate_list`: devices with a price on each row.
- `summary`: counts or totals of another sheet (a pivot, "model wise count"). Reading it would count units twice.
- `paperwork`: an invoice, purchase order, ledger, delivery or tax document.
- `other`: anything else (notes, terms, an empty template).

# header_row

The row number holding the column names (the row whose cells name the columns below it). Null when the sheet has none.

# columns

For each column under the header that holds something, its role. One role per column; when two columns could take the same role, both may.

- `device_type`: laptop, desktop, all-in-one, workstation, Chromebook.
- `brand`: the make (Dell, HP, Lenovo).
- `model`: the model name or number (Latitude 5490, EliteBook 840 G5, T480).
- `processor`: the CPU (i5, Core i5-8350U, Ryzen 5 3500U).
- `generation`: the processor's generation, when in a column of its own.
- `ram`: memory size or type.
- `storage`: SSD or hard-disk size or type (an HDD column and an SSD column are both `storage`).
- `screen`: the screen's size in inches. A column describing the screen's condition (scratches, spots, broken) is `detail`.
- `touch`: touch or non-touch.
- `graphics`: a graphics card.
- `grade`: the seller's grade or condition category for the whole unit (A, B, C, Grade A, A+, Excellent, Scrap). If two columns could be the grade, the one with the fewest distinct, letter-like values is `grade`; the other is `detail`.
- `working`: whether the unit works: Working, Not Working, Dead, No Power, Pass, Fail, OK. A column of free remarks is `detail`, even when some remarks say a unit is dead.
- `quantity`: how many units the row stands for (Qty, Nos, Units).
- `price`: a price for the row (Rate, Price, Amount).
- `unit_id`: tells one unit from another: serial number, tag, asset number, service tag, IMEI, a running number (1, 2, 3…).
- `detail`: everything else about one unit's condition: panel, hinge, keyboard, touch pad, base, battery health, cosmetic notes, remarks, test results per part.
- `other`: lot numbers, dates, locations, users, anything that isn't about the device.

# Rules

- Judge by the column's name and its values together. "RAM" holding "DDR4" and "RAM Capacity" holding "8GB" are both `ram`.
- Never guess a role from what a column usually holds in other files: if the name says one thing and the values another, go by the values.
- A sheet with no header row and no device rows: header_row null, columns empty.
