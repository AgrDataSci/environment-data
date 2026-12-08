# Climate indices from daily weather, computed with climatrends (>= 1.3.0).
#
#   Rscript indices.R daily.parquet out.csv --index rainfall,temperature
#   Rscript indices.R daily.parquet out.csv --index gdd --tbase 8 --equation b --degree-days 900
#   Rscript indices.R daily.parquet out.csv --index crop_sensitive --from 45 --to 65
#   Rscript indices.R daily.parquet frost.csv --index late_frost --tbase 4 --tfrost -2
#
# daily.parquet is the output of chirps-rainfall, chirts-temperature or agera5-climate,
# or their join on id and date, or any table with id, date and the variables below.
# Columns are found by name: rain from precip_mm or precip, Tmax from tmax_c or tmax,
# Tmin from tmin_c or tmin, latitude from cell_lat or lat (ETo only), day (optional).
# Writes CSV if out ends in .csv, else parquet. One row per id, or one row per event
# for late_frost. Indices are computed only on complete windows: an id whose rows stop short
# of the window asked for, or miss a day or value, gets NA and complete = FALSE, and is listed on stderr.

need = c("climatrends", "nanoparquet")
miss = need[!vapply(need, requireNamespace, logical(1), quietly = TRUE)]
if (length(miss) > 0) {
  stop("missing R packages: ", paste(miss, collapse = ", "),
       ". Install with install.packages(c(", paste0('"', miss, '"', collapse = ", "), "))", call. = FALSE)
}
if (packageVersion("climatrends") < "1.3.0") {
  stop("climatrends ", packageVersion("climatrends"), " is installed; 1.3.0 or newer is needed, ",
       "since some indices changed in 1.3.0. Install with ",
       "install.packages(\"climatrends\") or remotes::install_github(\"AgrDataSci/climatrends\")", call. = FALSE)
}

INDICES = c("rainfall", "temperature", "gdd", "crop_sensitive", "eto", "late_frost")
OPTIONS = c("index", "from", "to", "start", "end", "tbase", "equation", "tbase-max", "degree-days", "kc", "tfrost",
            "hts-mean", "hts-max", "hse", "cdi-mean", "cdi-max", "lethal")
NAMES = list(rain = c("precip_mm", "precip"), tmax = c("tmax_c", "tmax"),
             tmin = c("tmin_c", "tmin"), lat = c("cell_lat", "lat"))

parse_args = function(a) {
  if (length(a) < 2 || any(a %in% c("-h", "--help"))) {
    cat("Rscript indices.R daily.parquet out.csv --index rainfall,temperature,gdd,crop_sensitive,eto",
        "  [--from DAY --to DAY | --start YYYY-MM-DD --end YYYY-MM-DD]",
        "  [--tbase 10] [--equation default|a|b|c] [--tbase-max 45] [--degree-days N]",
        "  [--kc 1] [--tfrost -2]",
        "  [--hts-mean 32,35,38] [--hts-max 36,39,42] [--hse 31]",
        "  [--cdi-mean 22,23,24] [--cdi-max 27,28,29] [--lethal 43,46,49]", sep = "\n")
    quit(status = if (length(a) < 2) 1 else 0)
  }
  opt = list(input = a[1], output = a[2])
  rest = a[-(1:2)]
  if (length(rest) %% 2 != 0) stop("each option needs a value", call. = FALSE)
  for (i in seq(1, length(rest), by = 2)) {
    key = sub("^--", "", rest[i])
    # a mistyped option would otherwise be stored, never read, and its default used without a word
    if (!key %in% OPTIONS) stop("unknown option ", rest[i], "; options are ", paste0("--", OPTIONS, collapse = ", "), call. = FALSE)
    opt[[gsub("-", "_", key)]] = rest[i + 1]
  }
  opt
}

num = function(x, default = NULL) if (is.null(x)) default else as.numeric(strsplit(x, ",")[[1]])

read_table = function(path) {
  if (grepl("\\.csv$", path, ignore.case = TRUE)) {
    x = utils::read.csv(path, stringsAsFactors = FALSE, colClasses = c(id = "character"))
  } else {
    x = as.data.frame(nanoparquet::read_parquet(path))
  }
  # joining two weather outputs on id and date suffixes the columns both have (day_x and day_y in pandas, day.x
  # and day.y in R); take the first of each under its own name, so --from, --to and ETo find day and cell_lat
  base = sub("[._][xy]$", "", names(x))
  renamed = base != names(x) & !duplicated(base) & !base %in% names(x)
  names(x)[renamed] = base[renamed]
  x$id = as.character(x$id)  # keep identifiers as text, leading zeros included (colClasses above, for CSV)
  x$date = as.Date(x$date)
  x
}

write_table = function(x, path) {
  if (grepl("\\.csv$", path, ignore.case = TRUE)) {
    utils::write.csv(x, path, row.names = FALSE, na = "")
  } else {
    nanoparquet::write_parquet(x, path)
  }
}

pick = function(x, what, required) {
  hit = intersect(NAMES[[what]], names(x))
  if (length(hit) == 0) {
    if (required) stop("no ", what, " column; expected one of ", paste(NAMES[[what]], collapse = ", "), call. = FALSE)
    return(NULL)
  }
  hit[1]
}

# one window per id, in date order; complete when it spans the window asked for, with every day present with values
complete_window = function(w, cols, opt) {
  w = w[order(w$date), ]
  days = as.integer(diff(range(w$date))) + 1L
  spans = (is.null(opt$from) || min(w$day) == num(opt$from)) && (is.null(opt$to) || max(w$day) == num(opt$to)) &&
    (is.null(opt$start) || min(w$date) == as.Date(opt$start)) && (is.null(opt$end) || max(w$date) == as.Date(opt$end))
  ok = spans && nrow(w) == days && !anyDuplicated(w$date) && all(stats::complete.cases(w[, cols, drop = FALSE]))
  list(data = w, ok = ok)
}

per_id = function(w, idx, opt, col) {
  out = list()
  if ("rainfall" %in% idx) {
    out$rainfall = as.data.frame(climatrends::rainfall(w[[col$rain]]))
  }
  if ("temperature" %in% idx) {
    out$temperature = as.data.frame(climatrends::temperature(w[[col$tmax]], w[[col$tmin]]))
  }
  if ("gdd" %in% idx) {
    args = list(object = w[[col$tmax]], tmin = w[[col$tmin]], tbase = num(opt$tbase, 10),
                equation = if (is.null(opt$equation)) "default" else opt$equation)
    if (!is.null(opt$tbase_max)) args$tbase_max = num(opt$tbase_max)
    acc = do.call(climatrends::GDD, c(args, return.as = "acc"))$gdd
    g = data.frame(gdd = acc[length(acc)])
    if (!is.null(opt$degree_days)) {
      g$gdd_ndays = do.call(climatrends::GDD, c(args, return.as = "ndays", degree.days = num(opt$degree_days)))$gdd
    }
    out$gdd = g
  }
  if ("crop_sensitive" %in% idx) {
    out$crop_sensitive = as.data.frame(climatrends::crop_sensitive(
      w[[col$tmax]], w[[col$tmin]],
      hts_mean.threshold = num(opt$hts_mean), hts_max.threshold = num(opt$hts_max),
      hse.threshold = num(opt$hse), cdi_mean.threshold = num(opt$cdi_mean),
      cdi_max.threshold = num(opt$cdi_max), lethal.threshold = num(opt$lethal)))
  }
  if ("eto" %in% idx) {
    lat = if (is.null(col$lat)) NULL else w[[col$lat]][1]
    # the FAO daylight table stops at 60 degrees; climatrends 1.3.0 returns NA beyond 72.5
    if (!is.null(lat) && !is.na(lat) && abs(lat) > 60) {
      message(w$id[1], ": latitude beyond 60 degrees, ETo uses the 60 degree daylight values")
      lat = sign(lat) * 60
    }
    month = if (is.null(lat)) NULL else as.integer(format(w$date[1], "%m"))
    e = climatrends::ETo(w[[col$tmax]], w[[col$tmin]], Kc = num(opt$kc, 1), lat = lat, month = month)
    out$eto = data.frame(ETo = as.numeric(e$ETo))
  }
  do.call(cbind, unname(out))
}

main = function() {
  opt = parse_args(commandArgs(trailingOnly = TRUE))
  if (is.null(opt$index)) stop("give --index, one or more of ", paste(INDICES, collapse = ", "), call. = FALSE)
  idx = strsplit(opt$index, ",")[[1]]
  bad = setdiff(idx, INDICES)
  if (length(bad) > 0) {
    stop("unknown index ", paste(bad, collapse = ", "), "; choose from ", paste(INDICES, collapse = ", "), call. = FALSE)
  }
  if (!is.null(opt$equation) && !opt$equation %in% c("default", "a", "b", "c")) {
    stop("--equation must be one of default, a, b, c", call. = FALSE)
  }
  if (identical(opt$equation, "c") && is.null(opt$tbase_max)) {
    stop("--equation c needs --tbase-max, the temperature above which growth no longer speeds up", call. = FALSE)
  }
  if ("late_frost" %in% idx && length(idx) > 1) {
    stop("late_frost returns one row per event, so run it on its own", call. = FALSE)
  }

  x = read_table(opt$input)
  needs_rain = "rainfall" %in% idx
  needs_temp = any(idx != "rainfall")
  col = list(rain = pick(x, "rain", needs_rain), tmax = pick(x, "tmax", needs_temp),
             tmin = pick(x, "tmin", needs_temp), lat = pick(x, "lat", FALSE))
  if ("eto" %in% idx && is.null(col$lat)) {
    message("no latitude column: ETo uses p = 0.27 for every id")
  }

  # the window: days counted from each id's own day 0, or one calendar period for all
  if (!is.null(opt$from) || !is.null(opt$to)) {
    if (!"day" %in% names(x)) stop("--from and --to need a day column; fetch with --date-col and --days", call. = FALSE)
    x = x[x$day >= num(opt$from, -Inf) & x$day <= num(opt$to, Inf), ]
  }
  if (!is.null(opt$start)) x = x[x$date >= as.Date(opt$start), ]
  if (!is.null(opt$end)) x = x[x$date <= as.Date(opt$end), ]
  if (nrow(x) == 0) stop("no rows left in the window", call. = FALSE)

  vars = unlist(col[c(if (needs_rain) "rain", if (needs_temp) c("tmax", "tmin"))])
  gaps = character(0)
  rows = lapply(split(x, factor(x$id, levels = unique(x$id))), function(w) {
    cw = complete_window(w, vars, opt)
    w = cw$data
    head = data.frame(id = w$id[1], first_date = min(w$date), last_date = max(w$date),
                      n_days = as.integer(diff(range(w$date))) + 1L, complete = cw$ok)
    if (!cw$ok) {
      gaps <<- c(gaps, w$id[1])
      if ("late_frost" %in% idx) return(NULL)
      return(head)
    }
    if ("late_frost" %in% idx) {
      ev = as.data.frame(climatrends::late_frost(
        w[[col$tmax]], w[[col$tmin]], dates = w$date,
        tbase = num(opt$tbase, 4), tfrost = num(opt$tfrost, -2),
        equation = if (is.null(opt$equation)) "b" else opt$equation))
      ev$event = as.character(ev$event)
      return(cbind(id = w$id[1], ev))
    }
    cbind(head, per_id(w, idx, opt, col))
  })
  rows = Filter(Negate(is.null), unname(rows))
  if (length(rows) == 0) stop("no id has a complete window", call. = FALSE)
  # incomplete ids carry only the window columns; give them NA for every index
  full = Reduce(union, lapply(rows, names))
  res = do.call(rbind, lapply(rows, function(r) { r[setdiff(full, names(r))] = NA; r[full] }))
  rownames(res) = NULL
  if (length(gaps) > 0) {
    message("not computed, window is short of the period asked for or has missing days or values: ", paste(gaps, collapse = ", "))
  }
  write_table(res, opt$output)
  message("wrote ", nrow(res), " rows to ", opt$output)
}

main()
