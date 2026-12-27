#include <fcntl.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "rtklib.h"

#define OBSCORR_PEPH_MAXDTE 900.0    /* same as MAXDTE in preceph.c */
#define OBSCORR_PEPH_NMIN 11         /* same as NMAX+1 in preceph.c */
#define OBSCORR_SATPOS_CACHE_SEC 2.0 /* Satellite position cache validity duration (seconds) */
#define OBSCORR_CORR_CACHE_SEC \
  OBSCORR_SATPOS_CACHE_SEC /* MHM correction cache validity duration (seconds) */
#define MHM_MAGIC \
  "OCB1" /* MHM correction table file magic string */ /* [推定] 閉じ引用符が欠落。4文字と仮定 */
#define RECORD_FORMAT 0x1234                          /* Record format identifier */
#define MHM_HEADER_SIZE 28                            /* MHM correction table file header size */
#define MHM_RECORD_SIZE 32                            /* MHM correction table record size */
#define MHM_BOUND_TOL 1E-7                            /* Grid boundary tolerance (deg) */

/* Prototype Declaration */
int calc_satpos(obscorr_t* ctx, gtime_t teph, int ephopt, double* rs, double* dts, double* var,
                int* svh);
int calc_satazel(obscorr_t* ctx, const double* rs, int nobs, double* azel);
static int cmp_double(const void* a, const void* b);
static int unique_bounds(double* a, int n);
static int append_bound(double** a, int* n, double value);
static int check_uniform(const double* bounds, int nbound, double* origin, double* width);
static corrgrid_t* get_grid(corrtab_t* table, unsigned char sys, unsigned char prn,
                            unsigned char band);
static int find_cell_index(const corrgrid_t* grid, double el, double az);
static int build_mhm_index(corrtab_t* table);
static int find_mhm_boundary_index(const double* bounds, int nbound, double value);
int trace_mhm_correction(obscorr_t* ctx, const double* azel, int nobs);
int apply_mhm_correction(obscorr_t* ctx, const double* azel, int nobs);

/*
 * Initialize the correction context
 *
 *   ctx->rtcm does not decode messages by itself. execute_mhm_correction() makes it refer to the
 *   buffers of the stream converter (strconv_t), which allocates and frees them. The context owns
 *   only the precise ephemeris/clock (nav.peph, nav.pclk) read by load_sp3file(), so
 *   init_rtcm()/free_rtcm() must not be called for ctx->rtcm.
 */
int execute_init_rtcm(obscorr_t* ctx, gtime_t approx_time) {
  if (!ctx) return 0;
  memset(ctx, 0, sizeof(*ctx));
  /* Approximate GPST is required to resolve the time of incoming RTCM messages */
  ctx->rtcm.time = approx_time;
  ctx->initialized = 1;
  return 1;
}

/* set optional RTCM3 observation decoder */
void strsvrsetobscorr(strsvr_t* svr, obscorr_t* ctx) {
  if (svr) svr->obscorr = ctx;
}

/* Free the memory owned by the correction context: MHM table and precise ephemeris/clock.
 * The other buffers in ctx->rtcm belong to the stream converter and are freed by strconvfree() */
void execute_free_rtcm(obscorr_t* ctx) {
  if (!ctx) return;
  free_mhm(&ctx->mhm);
  free(ctx->rtcm.nav.peph);
  free(ctx->rtcm.nav.pclk);
  memset(ctx, 0, sizeof(*ctx));
}

/*
 * Load precise ephemeris (SP3) specified by -sp3
 *   path: SP3 file or a directory containing SP3 files
 *   Return: 1 if at least one epoch was loaded
 */
int load_sp3file(obscorr_t* ctx, const char* path) {
  char file[1024];
  nav_t* nav;

  if (!ctx || !ctx->initialized || !path || !*path) return 0;
  nav = &ctx->rtcm.nav;

  free(nav->peph);
  nav->peph = NULL;
  nav->ne = nav->nemax = 0;
  free(nav->pclk);
  nav->pclk = NULL;
  nav->nc = nav->ncmax = 0;
  ctx->sp3_loaded = 0;

  readsp3(file, nav, 0);
  ctx->sp3_loaded = nav->ne > 0;
  if (!ctx->sp3_loaded) {
    trace(3, "load_sp3file: no valid epochs found in %s\n", file);
  }
  return ctx->sp3_loaded;
}

/* Satellite position/clock from precise ephemeris (-sp3) at signal transmission time.
 * Unlike satposs (EPHOPT_PREC), a missing precise clock
 * does not reject the satellite (position only is enough for az/el).
 * Return: 1 on success, 0 if no pseudorange or no precise ephemeris */
static int satpos_peph(const obscorr_t* ctx, const obsd_t* obs, double* rs, double* dts,
                       double* var, int* svh) {
  gtime_t time;
  double pr = 0.0, dt[2] = {0}, dummy[6], dvar;
  int j;
  char tstr[40];

  for (j = 0; j < NFREQ; j++) {
    if ((pr = obs->P[j]) != 0.0) break;
  }
  if (j >= NFREQ) return 0;

  /* transmission time by pseudorange, then by satellite clock if available */
  time = timeadd(obs->time, -pr / CLIGHT);
  if (peph2pos(time, obs->sat, &ctx->rtcm.nav, 0, dummy, dt, &dvar)) {
    trace(3, "apply satellite clock correction dt[0]=%f\n", dt[0]);
    time = timeadd(time, -dt[0]);
  }
  if (!peph2pos(time, obs->sat, &ctx->rtcm.nav, 0, rs, dts, var)) {
    trace(3, "no precise ephemeris %s sat=%2d\n", time2str(obs->time, tstr, 3), obs->sat);
    return 0;
  }
  *svh = 0;
  return 1;
}

/* 1 if the loaded precise ephemeris covers the given epoch (same range check as pephpos()),
 * otherwise 0 */
static int peph_covers(const obscorr_t* ctx, gtime_t time) {
  const nav_t* nav = &ctx->rtcm.nav;

  if (!ctx->sp3_loaded || nav->ne < OBSCORR_PEPH_NMIN) return 0;
  if (timediff(time, nav->peph[0].time) < -OBSCORR_PEPH_MAXDTE) return 0;
  if (timediff(time, nav->peph[nav->ne - 1].time) > OBSCORR_PEPH_MAXDTE) return 0;
  return 1;
}

/*
 * Calculate satellite positions for the currently stored observation epoch.
 *   rs : MAXOBS * 6 doubles
 *   dts: MAXOBS * 2 doubles
 *   var: MAXOBS doubles
 *   svh: MAXOBS integers
 *   Return: 0 or less: invalid context or no usable satellite position
 *           positive  : number of satellites with nonzero positions
 *   Call this after obscorr_input() returns 1.
 */
int calc_satpos(obscorr_t* ctx, gtime_t teph, int ephopt, double* rs, double* dts, double* var,
                int* svh) {
  obsd_t miss_obs[MAXOBS];
  int miss_sat[MAXOBS], miss_n = 0;
  double miss_rs[MAXOBS * 6], miss_dts[MAXOBS * 2], miss_var[MAXOBS];
  int miss_svh[MAXOBS];
  int i, j, nvalid = 0, n;
  char satid[8], tstr[40];

  if (!ctx || !ctx->initialized || !rs || !dts || !var || !svh) return 0;
  n = ctx->rtcm.obs.n;
  if (n <= 0 || ctx->rtcm.obs.data == NULL) return 0;
  if (n > MAXOBS) n = MAXOBS;

  memset(rs, 0, sizeof(double) * MAXOBS * 6);
  memset(dts, 0, sizeof(double) * MAXOBS * 2);
  memset(var, 0, sizeof(double) * MAXOBS);
  memset(svh, 0, sizeof(int) * MAXOBS);

  /* -sp3: use precise ephemeris only if it covers this epoch,
   * otherwise fall back to broadcast ephemeris for the whole epoch */
  if (ephopt == EPHOPT_PREC && !peph_covers(ctx, ctx->rtcm.obs.data[0].time)) {
    trace(2, "calc_satpos: precise ephemeris does not cover %s, use broadcast\n",
          time2str(ctx->rtcm.obs.data[0].time, tstr, 0));
    ephopt = EPHOPT_BRDC;
  }

  /* Recompute only cache misses. The cache includes all satposs outputs. */
  for (i = 0; i < n; i++) {
    int sat = ctx->rtcm.obs.data[i].sat;
    int cache_i = sat - 1;
    int cached = cache_i >= 0 && cache_i < MAXSAT && ctx->satpos_cache_valid[cache_i] &&
                 ctx->satpos_cache_ephopt[cache_i] == ephopt &&
                 fabs(timediff(ctx->rtcm.obs.data[i].time, ctx->satpos_cache_time[cache_i])) <=
                     OBSCORR_SATPOS_CACHE_SEC;

    if (!cached && cache_i >= 0 && cache_i < MAXSAT) {
      for (j = 0; j < miss_n; j++) {
        if (miss_sat[j] == sat) break;
      }
      if (j == miss_n) {
        miss_obs[miss_n] = ctx->rtcm.obs.data[i];
        miss_sat[miss_n++] = sat;
      }
    }
  }

  if (miss_n > 0) {
    if (ephopt == EPHOPT_PREC) {
      /* precise ephemeris (-sp3) only; bypass satposs() so that a missing clock
       * does not drop the satellite */
      memset(miss_rs, 0, sizeof(double) * miss_n * 6);
      memset(miss_dts, 0, sizeof(double) * miss_n * 2);
      memset(miss_var, 0, sizeof(double) * miss_n);
      memset(miss_svh, 0, sizeof(int) * miss_n);
      for (i = 0; i < miss_n; i++) {
        satpos_peph(ctx, &miss_obs[i], &miss_rs[i * 6], &miss_dts[i * 2], &miss_var[i],
                    &miss_svh[i]);
      }
    } else {
      /* broadcast ephemeris from the input stream */
      satposs(teph, miss_obs, miss_n, &ctx->rtcm.nav, ephopt, miss_rs, miss_dts, miss_var,
              miss_svh);
    }
    for (i = 0; i < miss_n; i++) {
      int cache_i = miss_sat[i] - 1;

      ctx->satpos_cache_valid[cache_i] = 1;
      ctx->satpos_cache_time[cache_i] = miss_obs[i].time;
      ctx->satpos_cache_ephopt[cache_i] = ephopt;
      memcpy(ctx->satpos_cache_rs[cache_i], &miss_rs[i * 6], sizeof(ctx->satpos_cache_rs[cache_i]));
      memcpy(ctx->satpos_cache_dts[cache_i], &miss_dts[i * 2],
             sizeof(ctx->satpos_cache_dts[cache_i]));
      ctx->satpos_cache_var[cache_i] = miss_var[i];
      ctx->satpos_cache_svh[cache_i] = miss_svh[i];
    }
  }

  /* [推定] キャッシュから出力配列へ詰め直すループは大半が欠落。構造を推定して復元 */
  for (i = 0; i < n; i++) {
    int cache_i = ctx->rtcm.obs.data[i].sat - 1;

    if (cache_i < 0 || cache_i >= MAXSAT || !ctx->satpos_cache_valid[cache_i]) {
      if (ctx->rtcm.obs.data[i].sat > 0) {
        satno2id(ctx->rtcm.obs.data[i].sat, satid);
        trace(3,
              "calc_satpos: failed to calculate satellite position:"
              "time=%s sat=%s\n, observation data will be streamed without any correction\n",
              time2str(ctx->rtcm.obs.data[i].time, tstr, 3), satid);
      }
      continue;
    }

    memcpy(&rs[i * 6], ctx->satpos_cache_rs[cache_i], sizeof(ctx->satpos_cache_rs[cache_i]));
    memcpy(&dts[i * 2], ctx->satpos_cache_dts[cache_i], sizeof(ctx->satpos_cache_dts[cache_i]));
    var[i] = ctx->satpos_cache_var[cache_i];
    svh[i] = ctx->satpos_cache_svh[cache_i];

    if (rs[i * 6] != 0.0 || rs[i * 6 + 1] != 0.0 || rs[i * 6 + 2] != 0.0) {
      nvalid++;
    } else {
      satno2id(ctx->rtcm.obs.data[i].sat, satid);
      trace(3,
            "calc_satpos: failed to calculate satellite position: "
            "time %s sat %s\n, observation data will be streamed without any correction\n",
            time2str(ctx->rtcm.obs.data[i].time, tstr, 3), satid);
    }
  }
  return nvalid;
}

/* Set receiver position specified by -p/-px (ecef, m) */
void set_receiver_position(obscorr_t* ctx, const double* rr) {
  int i;

  if (!ctx || !rr) {
    trace(3, "set_receiver_position: invalid context or receiver position\n");
    return;
  }
  for (i = 0; i < 3; i++) ctx->rr[i] = rr[i];

  /* receiver position changed -> cached MHM corrections are stale */
  memset(ctx->corr_cache_valid, 0, sizeof(ctx->corr_cache_valid));
}

/*
 * Calculate satellite azimuth/elevation angles for the current epoch.
 *   rs  : satellite positions by calc_satpos() (MAXOBS * 6)
 *   nobs: number of observations
 *   azel: output (az,el) pairs (rad) (MAXOBS * 2)
 *   Receiver position: -p/-px position if set, otherwise
 *                      RTCM 1005/1006 station position.
 *   Return: 0       : receiver position unavailable (warned once to stdout)
 *           positive: number of satellites with azimuth/elevation computed
 */
int calc_satazel(obscorr_t* ctx, const double* rs, int nobs, double* azel) {
  const double* rr;
  double pos[3], e[3];
  char satid[8], tstr[40];
  int k, nvalid = 0;

  if (!ctx || !ctx->initialized || !rs || !azel) return 0;

  /* -p/-px position takes priority over RTCM 1005/1006 */
  if (norm(ctx->rr, 3) > 0.0) {
    rr = ctx->rr;
  } else if (norm(ctx->rtcm.sta.pos, 3) > 0.0) {
    rr = ctx->rtcm.sta.pos;
  } else {
    if (!ctx->pos_warned) {
      printf(
          "obscorr: receiver position unavailable, "
          "azimuth/elevation not computed, observation data will be streamed without any "
          "correction\n");
      trace(3,
            "calc_satazel: receiver position unavailable, azimuth/elevation not computed, "
            "observation data will be streamed without any correction\n");
      ctx->pos_warned = 1;
    }
    return 0;
  }
  ecef2pos(rr, pos);
  time2str(ctx->rtcm.time, tstr, 3);

  if (nobs > MAXOBS) nobs = MAXOBS;
  for (k = 0; k < nobs; k++) {
    azel[k * 2] = azel[k * 2 + 1] = 0.0;
    if (rs[k * 6] == 0.0 && rs[k * 6 + 1] == 0.0 && rs[k * 6 + 2] == 0.0) continue;
    if (geodist(&rs[k * 6], rr, e) <= 0.0) continue;
    satazel(pos, e, &azel[k * 2]);
    nvalid++;

    satno2id(ctx->rtcm.obs.data[k].sat, satid);
    /* Trace the calculated azimuth/elevation (level 4) */
    trace(4, "calculated az/el: %s %s az=%7.2f el=%6.2f deg\n", tstr, satid, azel[k * 2] * R2D,
          azel[k * 2 + 1] * R2D);
  }
  return nvalid;
}

/* Read the endian (2 bytes) as a 16-bit unsigned integer in little endian format */
static uint16_t mhm_u16(const unsigned char* p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }

/* Read the number of records (4 bytes) as a 32-bit unsigned integer in little-endian format */
static uint32_t mhm_u32(const unsigned char* p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Read a 32-bit floating-point number (4 bytes) in little-endian format */
static float mhm_f32(const unsigned char* p) {
  uint32_t u = mhm_u32(p);
  float value;

  memcpy(&value, &u, sizeof(value));
  return value;
}

/* Normalize the azimuth to the range [0, 360) degrees */
static double norm_az(double az) {
  az = fmod(az, 360.0);
  if (az < 0.0) az += 360.0;
  return az;
}

/*
 * Build grid boundaries and cell indexes for an MHM correction table
 *
 *   table: Correction table containing the loaded MHM records
 *   Return: 1 on success, or 0 if the table cannot be indexed
 */
static int build_mhm_index(corrtab_t* table) {
  int i, j;
  int el_nbound, az_nbound;
  int el_index, az_index;
  int cell_count;
  corrgrid_t* grid;
  mhm_record_bin_t* r;

  if (!table) return 0;

  /* Classify the records into grids by satellite, PRN, and band,
   * and create a boundary array specific to each grid */
  for (i = 0; i < (int)table->nrec; i++) {
    r = &table->record[i];
    grid = get_grid(table, r->sys, r->prn, r->band);
    if (!grid) return 0;
    if (!append_bound(&grid->el_bounds, &grid->nel, r->el_lo) ||
        !append_bound(&grid->el_bounds, &grid->nel, r->el_hi) ||
        !append_bound(&grid->az_bounds, &grid->naz, r->az_lo) ||
        !append_bound(&grid->az_bounds, &grid->naz, r->az_hi)) {
      return 0;
    }
  }

  /* Sort the boundaries, remove duplicates, and create the cell array */
  for (i = 0; i < table->ngrid; i++) {
    grid = &table->grid[i];
    el_nbound = grid->nel;
    az_nbound = grid->naz;
    if (!grid->el_bounds || !grid->az_bounds || el_nbound < 2 || az_nbound < 2) {
      continue;
    }
    qsort(grid->el_bounds, el_nbound, sizeof(double), cmp_double);
    qsort(grid->az_bounds, az_nbound, sizeof(double), cmp_double);
    el_nbound = unique_bounds(grid->el_bounds, el_nbound);
    az_nbound = unique_bounds(grid->az_bounds, az_nbound);
    grid->nel = el_nbound - 1;
    grid->naz = az_nbound - 1;
    if (grid->nel <= 0 || grid->naz <= 0) continue;

    cell_count = grid->nel * grid->naz;
    grid->cells = (int*)malloc(sizeof(int) * cell_count);
    if (!grid->cells) return 0;
    for (j = 0; j < cell_count; j++) {
      grid->cells[j] = -1;
    }
    grid->uniform_el = check_uniform(grid->el_bounds, el_nbound, &grid->el0, &grid->del);
    grid->uniform_az = check_uniform(grid->az_bounds, az_nbound, &grid->az0, &grid->daz);
  }

  /*
   * Enter the records into the cells
   * The azimuth boundaries differ between elevation rows, so the merged boundaries can split
   * one record into several cells: enter the record into every cell it covers
   * The same cell will be overwritten by a later record
   */
  for (i = 0; i < (int)table->nrec; i++) {
    r = &table->record[i];
    grid = get_grid(table, r->sys, r->prn, r->band);
    if (!grid || !grid->cells) continue;
    el_index = find_mhm_boundary_index(grid->el_bounds, grid->nel + 1, r->el_lo);
    az_index = find_mhm_boundary_index(grid->az_bounds, grid->naz + 1, r->az_lo);
    if (el_index < 0 || az_index < 0) continue;

    for (; el_index < grid->nel && grid->el_bounds[el_index] < r->el_hi - MHM_BOUND_TOL;
         el_index++) {
      for (j = az_index; j < grid->naz && grid->az_bounds[j] < r->az_hi - MHM_BOUND_TOL; j++) {
        grid->cells[el_index * grid->naz + j] = i;
      }
    }
  }
  return 1;
}

/*
 * Load an MHM binary correction table and build its lookup index
 *
 *   file : Path to the MHM binary file
 *   table: Correction table
 *   Return: 1 on success, or 0 if the file is invalid or cannot be loaded
 */
int load_mhm(const char* file, corrtab_t* table) {
  FILE* fp;
  unsigned char header[MHM_HEADER_SIZE];
  unsigned char buf[MHM_RECORD_SIZE];
  uint32_t nrec, i;

  if (!file || !table) {
    trace(3,
          "load_mhm: failed to load correction file: %s\n, observation data will be streamed "
          "without any correction\n",
          file ? file : "(null)");
    return 0;
  }
  memset(table, 0, sizeof(*table));

  fp = fopen(file, "rb");
  if (!fp) {
    trace(3,
          "load_mhm: failed to load correction file: %s\n, observation data will be streamed "
          "without any correction\n",
          file);
    return 0;
  }
  /* [推定] memcmp の比較長と、header[4..5] に対するチェックの有無が判読不能 */
  if (fread(header, 1, sizeof(header), fp) != sizeof(header) ||
      memcmp(header, MHM_MAGIC, strlen(MHM_MAGIC)) != 0 || mhm_u16(header + 6) != RECORD_FORMAT) {
    trace(3,
          "load_mhm: invalid correction file: %s\n, observation data will be streamed without "
          "any correction\n",
          file);
    fclose(fp);
    return 0;
  }
  nrec = mhm_u32(header + 8);
  if (nrec == 0) {
    fclose(fp);
    return 1;
  }
  table->record = (mhm_record_bin_t*)calloc(nrec, sizeof(mhm_record_bin_t));
  if (!table->record) {
    trace(3,
          "load_mhm: failed to allocate correction table: %s\n, observation data will be "
          "streamed without any correction\n",
          file);
    fclose(fp);
    return 0;
  }
  for (i = 0; i < nrec; i++) {
    mhm_record_bin_t* r = &table->record[i];

    if (fread(buf, 1, sizeof(buf), fp) != sizeof(buf)) {
      trace(3,
            "load_mhm: failed to read correction file: %s\n, observation data will be "
            "streamed without any correction\n",
            file);
      free(table->record);
      memset(table, 0, sizeof(*table));
      fclose(fp);
      return 0;
    }
    r->sys = buf[0];
    r->prn = buf[1];
    r->band = buf[2];
    r->el_lo = mhm_f32(buf + 4);
    r->el_hi = mhm_f32(buf + 8);
    r->az_lo = mhm_f32(buf + 12);
    r->az_hi = mhm_f32(buf + 16);
    r->ph = mhm_f32(buf + 20);
    r->pr = mhm_f32(buf + 24);
    r->count = (int32_t)mhm_u32(buf + 28);
  }
  table->nrec = nrec;

  if (!build_mhm_index(table)) {
    trace(3,
          "load_mhm: failed to build correction index: %s\n, observation data will be "
          "streamed without any correction\n",
          file);
    free_mhm(table);
    fclose(fp);
    return 0;
  }
  fclose(fp);
  return 1;
}

/*
 * Free the records and lookup index allocated for an MHM correction table.
 *   table: Correction table to release
 */
void free_mhm(corrtab_t* table) {
  int i;

  if (!table) return;
  for (i = 0; i < table->ngrid; i++) {
    free(table->grid[i].el_bounds);
    free(table->grid[i].az_bounds);
    free(table->grid[i].cells);
  }
  free(table->record);
  memset(table, 0, sizeof(*table));
}

/* Compare two double values for use with qsort() */
static int cmp_double(const void* a, const void* b) {
  const double da = *(const double*)a;
  const double db = *(const double*)b;

  if (da < db) return -1;
  if (da > db) return 1;
  return 0;
}

/* Remove duplicate or near-duplicate bounds in a sorted array of doubles */
static int unique_bounds(double* a, int n) {
  int i, m = 0;

  if (!a || n <= 0) return 0;
  for (i = 0; i < n; i++) {
    if (m == 0 || fabs(a[i] - a[m - 1]) > MHM_BOUND_TOL) {
      a[m++] = a[i];
    }
  }
  return m;
}

/* Append a new bound to the array of bounds, reallocating if necessary */
static int append_bound(double** a, int* n, double value) {
  double* tmp;

  tmp = (double*)realloc(*a, sizeof(double) * (*n + 1));
  if (!tmp) return 0;
  tmp[*n] = value;
  *a = tmp;
  (*n)++;
  return 1;
}

/*
 * Find or create a correction grid for a satellite system, PRN, and band
 *
 *   table: Correction table containing the grids
 *   sys  : Satellite system identifier
 *   prn  : Satellite PRN number
 *   band : Observation band number
 *   Return: Matching grid, or NULL if the table is invalid or full
 */
static corrgrid_t* get_grid(corrtab_t* table, unsigned char sys, unsigned char prn,
                            unsigned char band) {
  int i;

  if (!table) return NULL;
  for (i = 0; i < table->ngrid; i++) {
    if (table->grid[i].sys == sys && table->grid[i].prn == prn && table->grid[i].band == band) {
      return &table->grid[i];
    }
  }
  if (table->ngrid >= MHM_MAX_GRID) return NULL;
  memset(&table->grid[table->ngrid], 0, sizeof(table->grid[table->ngrid]));
  table->grid[table->ngrid].sys = sys;
  table->grid[table->ngrid].prn = prn;
  table->grid[table->ngrid].band = band;
  table->ngrid++;
  return &table->grid[table->ngrid - 1];
}

/*
 * Check if the bounds are uniformly spaced
 *
 *   bounds: Array of bounds
 *   nbound: Number of bounds
 *   origin: Pointer to store the first bound
 *   width : Pointer to store the uniform width
 *   Return: 1 if uniform, 0 otherwise
 */
static int check_uniform(const double* bounds, int nbound, double* origin, double* width) {
  int i;
  double w;

  if (!bounds || nbound < 2) return 0;
  w = bounds[1] - bounds[0];
  if (w <= 0.0) return 0;
  for (i = 2; i < nbound; i++) {
    if (fabs((bounds[i] - bounds[i - 1]) - w) > 1E-7) return 0;
  }
  *origin = bounds[0];
  *width = w;
  return 1;
}

/*
 * Find the index of the boundary that contains the given value
 *
 *   bounds: Array of bounds
 *   nbound: Number of bounds
 *   value : Value to locate
 *   Return: Index of the boundary, or -1 if out of range
 */
static int find_mhm_boundary_index(const double* bounds, int nbound, double value) {
  int lo, hi, mid;

  if (!bounds || nbound < 2) return -1;
  if (value < bounds[0] || value > bounds[nbound - 1]) return -1;

  /* The top end includes the upper limit */
  if (value == bounds[nbound - 1]) return nbound - 2;

  lo = 0;
  hi = nbound - 1;
  while (lo < hi) {
    mid = lo + (hi - lo) / 2;
    if (bounds[mid] <= value) {
      lo = mid + 1;
    } else {
      hi = mid;
    }
  }
  return lo - 1;
}

/*
 * Find the index of the cell in the correction grid for the given elevation and azimuth
 *
 *   grid: Pointer to the correction grid
 *   el  : Elevation angle
 *   az  : Azimuth angle (not normalized: the grid may extend beyond 360 degrees)
 *   Return: Index of the record, or -1 if out of range or no record covers the position
 */
static int find_cell_index(const corrgrid_t* grid, double el, double az) {
  int index_el;
  int index_az;

  if (!grid || !grid->cells) return -1;

  if (grid->uniform_el) {
    if (el < grid->el_bounds[0] || el > grid->el_bounds[grid->nel]) return -1;
    index_el = (int)floor((el - grid->el0) / grid->del);
    if (index_el == grid->nel) index_el = grid->nel - 1;
  } else {
    index_el = find_mhm_boundary_index(grid->el_bounds, grid->nel + 1, el);
  }
  if (grid->uniform_az) {
    if (az < grid->az_bounds[0] || az > grid->az_bounds[grid->naz]) return -1;
    index_az = (int)floor((az - grid->az0) / grid->daz);
    if (index_az == grid->naz) index_az = grid->naz - 1;
  } else {
    index_az = find_mhm_boundary_index(grid->az_bounds, grid->naz + 1, az);
  }
  if (index_el < 0 || index_el >= grid->nel || index_az < 0 || index_az >= grid->naz) {
    return -1;
  }
  return grid->cells[index_el * grid->naz + index_az];
}

/*
 * Find the cell in the correction table for the given satellite and observation parameters
 *
 *   table : Pointer to the correction table
 *   sys   : Satellite system identifier
 *   prn   : Satellite PRN number
 *   band  : Observation band number
 *   el_deg: Elevation angle in degrees
 *   az_deg: Azimuth angle in degrees
 *   ph    : Pointer to store the phase correction
 *   pr    : Pointer to store the pseudorange correction
 *   Return: 1 if the cell is found, 0 otherwise
 */
int find_cell(const corrtab_t* table, unsigned char sys, unsigned char prn, unsigned char band,
              double el_deg, double az_deg, double* ph, double* pr) {
  int i;
  int record_index;
  const corrgrid_t* grid;
  const mhm_record_bin_t* r;

  if (!table || !ph || !pr) return 0;

  grid = NULL;
  for (i = 0; i < table->ngrid; i++) {
    if (table->grid[i].sys == sys && table->grid[i].prn == prn && table->grid[i].band == band) {
      grid = &table->grid[i];
      break;
    }
  }
  if (!grid) return 0;

  az_deg = norm_az(az_deg);
  record_index = find_cell_index(grid, el_deg, az_deg);
  if (record_index < 0) {
    /* a cell crossing north is stored with az_hi (or both limits) above 360 degrees */
    record_index = find_cell_index(grid, el_deg, az_deg + 360.0);
  }
  if (record_index < 0 || record_index >= (int)table->nrec) return 0;

  r = &table->record[record_index];
  *ph = r->ph;
  *pr = r->pr;
  return 1;
}

/*
 * Get MHM corrections for all bands of one observation.
 *   The grid cell depends only on azimuth/elevation, which do not change over a few epochs,
 *   so the result is cached per satellite for OBSCORR_CORR_CACHE_SEC and the grid search is
 *   skipped on a cache hit. The cache is invalidated when the receiver position changes
 *   (set_receiver_position(), RTCM 1005/1006).
 *
 *   ctx  : Pointer to the obscorr context
 *   obs  : Observation (satellite number and time)
 *   azel : (az,el) of the satellite (rad)
 *   found: MHM_NBAND flags (1: cell found for band index+1)
 *   ph   : MHM_NBAND phase corrections (cycle)
 *   pr   : MHM_NBAND pseudorange corrections (m)
 *   Return: 1 if successful, 0 if the satellite number is invalid
 */
static int get_mhm_correction(obscorr_t* ctx, const obsd_t* obs, const double* azel,
                              unsigned char* found, double* ph, double* pr) {
  char satid[8];
  unsigned char sys, prn;
  int band, cache_i = obs->sat - 1;

  if (cache_i < 0 || cache_i >= MAXSAT) return 0;

  if (ctx->corr_cache_valid[cache_i] &&
      fabs(timediff(obs->time, ctx->corr_cache_time[cache_i])) <= OBSCORR_CORR_CACHE_SEC) {
    memcpy(found, ctx->corr_cache_found[cache_i], sizeof(ctx->corr_cache_found[cache_i]));
    memcpy(ph, ctx->corr_cache_ph[cache_i], sizeof(ctx->corr_cache_ph[cache_i]));
    memcpy(pr, ctx->corr_cache_pr[cache_i], sizeof(ctx->corr_cache_pr[cache_i]));
    return 1;
  }
  satno2id(obs->sat, satid);
  sys = (unsigned char)satid[0];
  prn = (unsigned char)atoi(satid + 1);

  for (band = 0; band < MHM_NBAND; band++) {
    ph[band] = pr[band] = 0.0;
    found[band] = (unsigned char)find_cell(&ctx->mhm, sys, prn, (unsigned char)(band + 1),
                                           azel[1] * R2D, azel[0] * R2D, &ph[band], &pr[band]);
  }
  ctx->corr_cache_valid[cache_i] = 1;
  ctx->corr_cache_time[cache_i] = obs->time;
  memcpy(ctx->corr_cache_found[cache_i], found, sizeof(ctx->corr_cache_found[cache_i]));
  memcpy(ctx->corr_cache_ph[cache_i], ph, sizeof(ctx->corr_cache_ph[cache_i]));
  memcpy(ctx->corr_cache_pr[cache_i], pr, sizeof(ctx->corr_cache_pr[cache_i]));
  return 1;
}

/* Trace MHM corrections for the given observations
 *   ctx : Pointer to the obscorr context
 *   azel: Array of azimuth and elevation angles
 *   nobs: Number of observations
 *   Return: 1 if successful, 0 otherwise
 */
int trace_mhm_correction(obscorr_t* ctx, const double* azel, int nobs) {
  int i, band;
  char satid[8], tstr[40];
  unsigned char found[MHM_NBAND];
  double ph[MHM_NBAND], pr[MHM_NBAND];
  const obsd_t* obs;

  if (!ctx || !azel || !ctx->mhm_loaded) return 0;
  if (nobs > MAXOBS) nobs = MAXOBS;

  for (i = 0; i < nobs; i++) {
    obs = &ctx->rtcm.obs.data[i];
    if (obs->sat <= 0) continue;
    if (azel[i * 2] == 0.0 && azel[i * 2 + 1] == 0.0) continue;
    if (!get_mhm_correction(ctx, obs, &azel[i * 2], found, ph, pr)) continue;

    satno2id(obs->sat, satid);
    for (band = 0; band < MHM_NBAND; band++) {
      if (found[band]) {
        /* Trace the MHM correction (level 4) */
        trace(4,
              "mhm correction: time=%s sat=%s band=%d "
              "az=%.3f el=%.3f ph=%.6f pr=%.6f\n",
              time2str(obs->time, tstr, 3), satid, band + 1, azel[i * 2] * R2D,
              azel[i * 2 + 1] * R2D, ph[band], pr[band]);
      } else {
        trace(3,
              "mhm correction cell not found: time=%s sat=%s band=%d "
              "az=%.3f el=%.3f\n, observation data will be streamed without any "
              "correction\n",
              time2str(obs->time, tstr, 3), satid, band + 1, azel[i * 2] * R2D,
              azel[i * 2 + 1] * R2D);
      }
    }
  }
  return 1;
}

/*
 * Get the MHM band index of a signal stored in an extended slot
 *   The phase corrections are in cycles of the carrier of the band, so a signal of the same band
 *   on another carrier (GLONASS G1a/G2a) must not be corrected.
 *
 *   sat : Satellite number
 *   code: Observation code (CODE_???)
 *   Return: Band index (0:L1, 1:L2, 2:L5), or -1 if the signal is not covered by the MHM
 */
static int ext_signal_band(int sat, uint8_t code) {
  const char* sig = code2obs(code);
  int band, sys = satsys(sat, NULL);

  if (code == CODE_NONE) return -1;
  if (sys == SYS_GLO && (sig[0] == '4' || sig[0] == '6')) return -1;
  band = code2idx(sys, code);
  return band < MHM_NBAND ? band : -1;
}

/*
 * Subtract the MHM corrections from the observation in a slot (missing values are left as 0)
 *
 *   obs : Observation to correct
 *   slot: Index of L[] and P[]
 *   band: MHM band index
 *   ph  : Phase correction (cycle)
 *   pr  : Pseudorange correction (m)
 */
static void correct_slot(obsd_t* obs, int slot, int band, double ph, double pr) {
  char satid[8], tstr[40];
  double l_before = obs->L[slot], p_before = obs->P[slot];

  if (obs->L[slot] != 0.0) obs->L[slot] -= ph;
  if (obs->P[slot] != 0.0) obs->P[slot] -= pr;

  satno2id(obs->sat, satid);
  trace(3,
        "mhm applied: time=%s sat=%s band=%d sig=%s "
        "L=%.6f -> %.6f P=%.6f -> %.6f "
        "ph=%.6f pr=%.6f\n",
        time2str(obs->time, tstr, 3), satid, band + 1, code2obs(obs->code[slot]), l_before,
        obs->L[slot], p_before, obs->P[slot], ph, pr);
}

/*
 * Apply MHM corrections to the given observations
 *
 *   ctx : Pointer to the obscorr context
 *   azel: Array of azimuth and elevation angles
 *   nobs: Number of observations
 *   Return: 1 if successful, 0 otherwise
 */
int apply_mhm_correction(obscorr_t* ctx, const double* azel, int nobs) {
  int i, j, band;
  unsigned char found[MHM_NBAND];
  double ph[MHM_NBAND], pr[MHM_NBAND];
  obsd_t* obs;

  if (!ctx || !azel || !ctx->mhm_loaded) return 0;
  if (nobs > MAXOBS) nobs = MAXOBS;

  for (i = 0; i < nobs; i++) {
    obs = &ctx->rtcm.obs.data[i];
    if (obs->sat <= 0) continue;
    if (azel[i * 2] == 0.0 && azel[i * 2 + 1] == 0.0) continue;
    if (!get_mhm_correction(ctx, obs, &azel[i * 2], found, ph, pr)) continue;

    /* Map bands 1, 2, and 3 to L[0], P[0]/L[1], P[1]/L[2], P[2], respectively */
    for (band = 0; band < MHM_NBAND; band++) {
      if (found[band]) correct_slot(obs, band, band, ph[band], pr[band]);
    }
    /* The other signals of the same bands (e.g. L2X if L2W is in L[1]) are in the extended slots */
    for (j = NFREQ; j < NFREQ + NEXOBS; j++) {
      band = ext_signal_band(obs->sat, obs->code[j]);
      if (band >= 0 && found[band]) correct_slot(obs, j, band, ph[band], pr[band]);
    }
  }
  return 1;
}

/*
 * Execute MHM correction
 *
 *   ctx      : Pointer to the obscorr context
 *   rtcm_data: RTCM data of the stream converter. The observations are corrected in place
 */
void execute_mhm_correction(obscorr_t* ctx, rtcm_t* rtcm_data) {
  double rs[MAXOBS * 6], dts[MAXOBS * 2], var[MAXOBS], azel[MAXOBS * 2];
  int svh[MAXOBS];
  int nobs;
  int nvalid = 0;
  nav_t* nav = &ctx->rtcm.nav;
  peph_t* peph = nav->peph;
  pclk_t* pclk = nav->pclk;
  int ne = nav->ne, nemax = nav->nemax, nc = nav->nc, ncmax = nav->ncmax;

  /* Refer to the buffers of the converter, but keep the precise ephemeris/clock of the context
   * (those of the converter are not initialized) */
  ctx->rtcm = *rtcm_data;
  nav->peph = peph;
  nav->ne = ne;
  nav->nemax = nemax;
  nav->pclk = pclk;
  nav->nc = nc;
  nav->ncmax = ncmax;
  nobs = ctx->rtcm.obs.n < MAXOBS ? ctx->rtcm.obs.n : MAXOBS;

  nvalid = calc_satpos(ctx, ctx->rtcm.time, ctx->sp3_loaded ? EPHOPT_PREC : EPHOPT_BRDC, rs, dts,
                       var, svh);
  /* azel is not set if the receiver position is unavailable: do not correct */
  if (nvalid > 0 && calc_satazel(ctx, rs, nobs, azel) > 0 && ctx->mhm_loaded) {
    trace_mhm_correction(ctx, azel, nobs);
    apply_mhm_correction(ctx, azel, nobs);
  }
}

/* copy the corrected observation data to the streamed observation data */
void copy_corrected_obs(rtcm_t* out, const obscorr_t* oc) {
  const obsd_t* src;
  obsd_t* dst;
  int i, j, k, ns, ncopy = 0;

  if (!oc || !oc->initialized || !oc->mhm_loaded) return;

  ns = oc->rtcm.obs.n < MAXOBS ? oc->rtcm.obs.n : MAXOBS;
  for (i = 0; i < out->obs.n && i < MAXOBS; i++) {
    dst = out->obs.data + i;

    /* same decoder and same byte stream -> usually same index */
    j = (i < ns && oc->rtcm.obs.data[i].sat == dst->sat) ? i : -1;
    for (k = 0; j < 0 && k < ns; k++) {
      if (oc->rtcm.obs.data[k].sat == dst->sat) j = k;
    }
    if (j < 0) continue;

    src = oc->rtcm.obs.data + j;
    if (fabs(timediff(src->time, dst->time)) > DTTOL) {
      trace(2, "copy_corrected_obs: epoch mismatch sat=%d\n", dst->sat);
      continue;
    }
    for (k = 0; k < NFREQ + NEXOBS; k++) {
      dst->L[k] = src->L[k];
      dst->P[k] = src->P[k];
    }
    ncopy++;
  }
  trace(3, "copy_corrected_obs: nobs=%d ncopy=%d\n", out->obs.n, ncopy);
}

/* check the file's last modefied date */
int get_file_mtime(const char* filename, time_t* mtime) {
  int fd;
  struct stat st;

  fd = open(filename, O_RDONLY);
  if (fd < 0) return 0;
  if (fstat(fd, &st) != 0) {
    close(fd);
    return 0;
  }
  close(fd);
  *mtime = st.st_mtime;
  return 1;
}

/* reload input file */
void reload_files(obscorr_t* obscorr, const char* corrfile, const char* sp3file) {
  uint32_t now;
  time_t mtime;

  if (!obscorr) return;

  now = tickget();
  if ((uint32_t)(now - obscorr->last_check) < (uint32_t)obscorr->reload_interval * 1000U) {
    return;
  }
  obscorr->last_check = now;

  if (corrfile && *corrfile) {
    if (get_file_mtime(corrfile, &mtime)) {
      if (!obscorr->corr_stat_valid || obscorr->corr_mtime != mtime) {
        if (load_mhm(corrfile, &obscorr->mhm)) {
          obscorr->corr_mtime = mtime;
          obscorr->corr_stat_valid = 1;
          obscorr->mhm_loaded = 1;
          trace(4, "correction file reloaded: %s\n", corrfile);
        } else {
          trace(3, "correction file reload failed: %s\n", corrfile);
        }
      }
    }
  }

  if (sp3file && *sp3file) {
    if (get_file_mtime(sp3file, &mtime)) {
      if (!obscorr->sp3_stat_valid || obscorr->sp3_mtime != mtime) {
        if (load_sp3file(obscorr, sp3file)) {
          obscorr->sp3_mtime = mtime;
          obscorr->sp3_stat_valid = 1;
          trace(4, "sp3 file reloaded: %s\n", sp3file);
        } else {
          trace(3, "sp3 file reload failed: %s\n", sp3file);
        }
      }
    }
  }
}