# Offline test of skills/climate-hazards. No network once the R packages are installed.
#
#   Rscript tests/test_indices.R
#
# Runs scripts/indices.R on the reference series for every case in reference_values.csv
# and checks each value, the late frost events, and that a window with a gap is not computed.

root = local({
  a = commandArgs(trailingOnly = FALSE)
  f = sub("^--file=", "", a[grepl("^--file=", a)])
  normalizePath(file.path(dirname(f), ".."))
})
skill = file.path(root, "skills", "climate-hazards")
script = file.path(skill, "scripts", "indices.R")
ref = file.path(skill, "references")
rscript = file.path(R.home("bin"), "Rscript")
series = file.path(ref, "reference_series.csv")

run = function(input, output, args) {
  out = system2(rscript, c(script, input, output, args), stdout = TRUE, stderr = TRUE)
  status = attr(out, "status")
  if (!is.null(status) && status != 0) stop(paste(out, collapse = "\n"))
  out
}

failed = 0
expect = function(ok, what) {
  cat(if (ok) "ok  " else "FAIL", what, "\n")
  if (!ok) failed <<- failed + 1
}

values = read.csv(file.path(ref, "reference_values.csv"), colClasses = c(id = "character"))
for (case in unique(values$case)) {
  v = values[values$case == case, ]
  out = tempfile(fileext = ".csv")
  invisible(run(series, out, strsplit(v$args[1], " ")[[1]]))
  got = read.csv(out, colClasses = c(id = "character"))
  g = mapply(function(i, k) got[[k]][got$id == i], v$id, v$index)
  ok = all(abs(g - v$value) <= 1e-6 * pmax(1, abs(v$value)))
  expect(ok, sprintf("%s, %d values", case, nrow(v)))
}

frost = read.csv(file.path(ref, "reference_late_frost.csv"), colClasses = c(id = "character"))
out = tempfile(fileext = ".csv")
invisible(run(series, out, c("--index", "late_frost")))
got = read.csv(out, colClasses = c(id = "character"))
expect(identical(got[c("id", "date", "event", "duration")], frost[c("id", "date", "event", "duration")]) &&
         all(abs(got$gdd - frost$gdd) <= 1e-6 * pmax(1, abs(frost$gdd))),
       sprintf("late_frost, %d events", nrow(frost)))

# a missing day and a missing value: those ids get NA and complete = FALSE, the others are computed
x = read.csv(series, colClasses = c(id = "character"))
x = x[!(x$id == "tropical" & x$day == 10), ]
x$tmin[x$id == "temperate" & x$day == 50] = NA
gaps = tempfile(fileext = ".csv")
write.csv(x, gaps, row.names = FALSE)
out = tempfile(fileext = ".csv")
msg = run(gaps, out, c("--index", "rainfall,temperature"))
got = read.csv(out, colClasses = c(id = "character"))
expect(identical(got$complete, c(FALSE, FALSE, TRUE)) && all(is.na(got$MLDS[1:2])) && !is.na(got$MLDS[3]) &&
         any(grepl("tropical, temperate", msg)),
       "windows with gaps are listed and not computed")

# beyond 60 degrees ETo uses the 60 degree daylight values instead of NA
x = read.csv(series, colClasses = c(id = "character"))
x = x[x$id == "temperate", ]
high = x; high$id = "lat78"; high$lat = 78
at60 = x; at60$id = "lat60"; at60$lat = 60
polar = tempfile(fileext = ".csv")
write.csv(rbind(high, at60), polar, row.names = FALSE)
out = tempfile(fileext = ".csv")
invisible(run(polar, out, c("--index", "eto")))
got = read.csv(out, colClasses = c(id = "character"))
expect(!anyNA(got$ETo) && isTRUE(all.equal(got$ETo[1], got$ETo[2])), "ETo beyond 60 degrees uses the 60 degree row")

# a mistyped option stops the run instead of falling back to its default
msg = tryCatch(run(series, tempfile(fileext = ".csv"), c("--index", "gdd", "--tbas", "8")), error = conditionMessage)
expect(grepl("unknown option --tbas", msg), "a mistyped option is refused")

# a join of two weather outputs on id and date, as pandas writes it: day and cell_lat get suffixes
x = read.csv(series, colClasses = c(id = "character"))
joined = x; joined$day_x = joined$day; joined$day_y = joined$day; joined$day = NULL
joined$cell_lat_x = joined$lat; joined$lat = NULL
both = tempfile(fileext = ".csv")
write.csv(joined, both, row.names = FALSE)
out = tempfile(fileext = ".csv")
invisible(run(both, out, c("--index", "rainfall,eto", "--from", "0", "--to", "29")))
got = read.csv(out, colClasses = c(id = "character"))
expect(all(got$n_days == 30) && !anyNA(got$ETo), "a joined file is read through its suffixed day and cell_lat columns")

# a window asked for beyond a point's rows is not computed: tropical's series ends early
x = read.csv(series, colClasses = c(id = "character"))
x = x[!(x$id == "tropical" & x$day > 20), ]
short = tempfile(fileext = ".csv")
write.csv(x, short, row.names = FALSE)
out = tempfile(fileext = ".csv")
invisible(run(short, out, c("--index", "rainfall", "--from", "0", "--to", "29")))
got = read.csv(out, colClasses = c(id = "character"))
expect(identical(got$complete, got$id != "tropical") && is.na(got$MLDS[got$id == "tropical"]), "a window short of the period asked for is not computed")

# an id with leading zeros keeps them through a CSV input
x = read.csv(series, colClasses = c(id = "character"))
x$id[x$id == "tropical"] = "007"
zeros = tempfile(fileext = ".csv")
write.csv(x, zeros, row.names = FALSE)
out = tempfile(fileext = ".csv")
invisible(run(zeros, out, c("--index", "gdd")))
expect("007" %in% read.csv(out, colClasses = c(id = "character"))$id, "an id keeps its leading zeros")

if (failed > 0) quit(status = 1)
