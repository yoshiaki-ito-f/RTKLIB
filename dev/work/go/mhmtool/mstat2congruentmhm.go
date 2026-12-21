package main

import (
	"encoding/csv"
	"errors"
	"flag"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

type StatRecord struct {
	PRN       string
	Freq      int
	Azimuth   float64
	Elevation float64
	PhaseRes  float64
	CodeRes   float64
	Snr       int
}

type GridStats struct {
	Key        string
	PRN        string
	Freq       int
	AzMin      float64
	AzMax      float64
	ElMin      float64
	ElMax      float64
	Mean       float64
	Median     float64
	StdDev     float64
	CodeMean   float64
	CodeMedian float64
	CodeStdDev float64
	SnrMean    float64
	SnrMedian  float64
	SnrStdDev  float64
	Count      int
}

func main() {
	// コマンドライン引数の定義
	statPath := flag.String("statPath", "", "Stat file regex path(s), space-separated (required)")
	outputPath := flag.String("outputPath", "", "Output file path (required)")
	azGridSize := flag.Float64("azGridSize", 0, "Azimuth grid size (required)")
	elGridSize := flag.Float64("elGridSize", 0, "Elevation grid size (required)")
	elGridExtend := flag.Float64("elGridExtend", 0, "Elevation grid extend (optional)")
	startTime := flag.String("startTime", "", "Start time in format %Y%m%d%H%M%S (optional)")
	endTime := flag.String("endTime", "", "End time in format %Y%m%d%H%M%S (optional)")
	ddFlag := flag.Bool("ddFlag", true, "double-difference flag (optional)")
	flag.Parse()

	// 位置引数が残っている場合はエラー（bool フラグを "-ddFlag false" と書くと "false" が位置引数扱いになり無視されるため）
	if flag.NArg() > 0 {
		fmt.Println("Error: unexpected positional arguments:", flag.Args(), "(bool flags must be written as -ddFlag=false)")
		flag.Usage()
		os.Exit(1)
	}

	// 必須引数のチェック
	if err := validateArgs(*statPath, *outputPath, *azGridSize, *elGridSize); err != nil {
		fmt.Println("Error:", err)
		flag.Usage()
		os.Exit(1)
	}

	// 開始日時と終了日時のパース
	start, end, err := parseTimeRange(*startTime, *endTime)
	if err != nil {
		fmt.Println("Error:", err)
		os.Exit(1)
	}

	// ファイルの読み込み
	files, err := resolveStatPaths(*statPath)
	if err != nil {
		fmt.Println("Error:", err)
		os.Exit(1)
	}

	records, err := loadStatFiles(files, start, end)
	if err != nil {
		fmt.Println("Error loading stat files:", err)
		os.Exit(1)
	}

	// グリッド統計の計算
	gridStats := calculateGridStatsAllGrids(records, *azGridSize, *elGridSize, *elGridExtend, *ddFlag)

	// スタックファイルの出力
	if err := writeStackFile(*outputPath, gridStats); err != nil {
		fmt.Println("Error writing output file:", err)
		os.Exit(1)
	}

	fmt.Println("Processing completed successfully.")
}

func validateArgs(statPath, outputPath string, azGridSize, elGridSize float64) error {
	if statPath == "" || outputPath == "" || azGridSize <= 0 || elGridSize <= 0 {
		return errors.New("missing required arguments")
	}
	return nil
}

// resolveStatPaths は、スペース区切りの正規表現ファイルパターン文字列を受け取り、
// 各パターンにマッチする1つ以上のファイルパスを解決して返す。
// パターン中の正規表現メタ文字を含まない先頭のディレクトリ部分を基準ディレクトリとし、
// その直下(非再帰)のファイル名を正規表現でマッチさせる。
func resolveStatPaths(statPath string) ([]string, error) {
	patterns := strings.Fields(statPath)
	if len(patterns) == 0 {
		return nil, errors.New("no file pattern specified")
	}

	seen := make(map[string]bool)
	var files []string
	for _, pattern := range patterns {
		dir, namePattern := splitRegexPattern(pattern)
		re, err := regexp.Compile("^" + namePattern + "$")
		if err != nil {
			return nil, fmt.Errorf("invalid regex pattern %q: %w", pattern, err)
		}
		entries, err := os.ReadDir(dir)
		if err != nil {
			return nil, fmt.Errorf("cannot read directory %q for pattern %q: %w", dir, pattern, err)
		}
		for _, entry := range entries {
			if entry.IsDir() {
				continue
			}
			if re.MatchString(entry.Name()) {
				fullPath := filepath.Join(dir, entry.Name())
				if !seen[fullPath] {
					seen[fullPath] = true
					files = append(files, fullPath)
				}
			}
		}
	}
	if len(files) == 0 {
		return nil, errors.New("no files matched the given pattern(s)")
	}
	return files, nil
}

// splitRegexPattern は、パターン文字列を「正規表現メタ文字を含まない先頭ディレクトリ部分」と
// 「残りのファイル名部分の正規表現」に分割する。
// ディレクトリ部分が特定できない場合はカレントディレクトリ "." を返す。
var regexMetaChars = regexp.MustCompile(`[.*+?()\[\]{}|^$\\]`)

func splitRegexPattern(pattern string) (dir string, namePattern string) {
	parts := strings.Split(pattern, "/")
	cut := len(parts) - 1 // 最後の要素は常にファイル名部分とみなす
	for i, p := range parts[:len(parts)-1] {
		if regexMetaChars.MatchString(p) {
			cut = i
			break
		}
	}
	dirParts := parts[:cut]
	nameParts := parts[cut:]
	dir = strings.Join(dirParts, "/")
	if dir == "" {
		dir = "."
	}
	namePattern = strings.Join(nameParts, "/")
	return dir, namePattern
}

// parseTimeRange は、開始時刻と終了時刻を文字列形式で受け取り、
// それらを time.Time 型に変換します。
// 時刻のフォーマットは "20060102150405"（例: 20230101123045）である必要があります。
// 開始時刻または終了時刻が無効なフォーマットの場合、エラーを返します。
//
// 引数:
//   - startTime: 開始時刻を表す文字列（フォーマット: "20060102150405"）
//   - endTime: 終了時刻を表す文字列（フォーマット: "20060102150405"）
//
// 戻り値:
//   - time.Time: 変換された開始時刻
//   - time.Time: 変換された終了時刻
//   - error: フォーマットが無効な場合に返されるエラー
func parseTimeRange(startTime, endTime string) (time.Time, time.Time, error) {
	var start, end time.Time
	var err error
	if startTime != "" {
		start, err = time.Parse("20060102150405", startTime)
		if err != nil {
			return time.Time{}, time.Time{}, errors.New("invalid start time format")
		}
	}
	if endTime != "" {
		end, err = time.Parse("20060102150405", endTime)
		if err != nil {
			return time.Time{}, time.Time{}, errors.New("invalid end time format")
		}
	}
	return start, end, nil
}

// loadStatFiles は、指定されたファイルリストを読み込み、指定された期間内の
// StatRecord を抽出して返します。
//
// 引数:
//   - files: 読み込むファイルパスのスライス。
//   - start: 抽出するレコードの開始時刻。
//   - end: 抽出するレコードの終了時刻。
//
// 戻り値:
//   - []StatRecord: 抽出された StatRecord のスライス。
//   - error: エラーが発生した場合、その詳細を含むエラー。
//
// 各ファイルは parseStatFile 関数を使用して解析されます。
// ファイルの解析中にエラーが発生した場合、そのエラーとともに処理が中断されます。
func loadStatFiles(files []string, start, end time.Time) ([]StatRecord, error) {
	var records []StatRecord
	for _, file := range files {
		fileRecords, err := parseStatFile(file, start, end)
		if err != nil {
			return nil, fmt.Errorf("error parsing file %s: %w", file, err)
		}
		records = append(records, fileRecords...)
	}
	return records, nil
}

func parseStatFile(filePath string, start, end time.Time) ([]StatRecord, error) {
	file, err := os.Open(filePath)
	if err != nil {
		return nil, err
	}
	defer file.Close()

	return parseCSV(file, start, end)
}

func parseCSV(reader io.Reader, start, end time.Time) ([]StatRecord, error) {
	var records []StatRecord
	scanner := csv.NewReader(reader)
	scanner.FieldsPerRecord = -1
	scanner.Comma = ','

	for {
		row, err := scanner.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, err
		}

		// カラム数が不足している行はスキップ
		if len(row) < 11 {
			continue
		}

		// 有効フラグが1でない場合はスキップ
		if row[9] != "1" {
			continue
		}

		// 時間フィルタリング（他のカラムのパース前に判定し、範囲外の行は早期スキップ）
		if !isWithinTimeRange(row, start, end) {
			continue
		}

		// 必要なカラムをパース
		prn := row[3]
		freq, _ := strconv.Atoi(row[4])
		azimuth, _ := strconv.ParseFloat(row[5], 64)
		elevation, _ := strconv.ParseFloat(row[6], 64)
		codeRes, _ := strconv.ParseFloat(row[7], 64)
		phaseRes, _ := strconv.ParseFloat(row[8], 64)
		snr, _ := strconv.Atoi(row[10])

		// phaseResが0の場合スキップ（絶対値で1e-6未満）
		if math.Abs(phaseRes) < 1e-6 {
			if math.Abs(codeRes) < 1e-6 {
				continue
			}
		}

		records = append(records, StatRecord{prn, freq, azimuth, elevation, phaseRes, codeRes, snr})
	}

	return records, nil
}

// isWithinTimeRange は、指定された行データ (row) が開始時刻 (start) と終了時刻 (end) の範囲内に
// 含まれているかを判定します。
//
// 引数:
//   - row: GPS週 (row[1]) と GPS秒 (row[2]) を含む文字列スライス。
//   - start: 範囲の開始時刻を表す time.Time オブジェクト。ゼロ値の場合は制限なし。
//   - end: 範囲の終了時刻を表す time.Time オブジェクト。ゼロ値の場合は制限なし。
//
// 戻り値:
//   - bool: 行データが指定された時刻範囲内に含まれている場合は true、そうでない場合は false を返します。
func isWithinTimeRange(row []string, start, end time.Time) bool {
	if start.IsZero() && end.IsZero() {
		return true
	}

	gpsWeek, _ := strconv.Atoi(row[1])
	gpsSec, _ := strconv.ParseFloat(row[2], 64)
	utcTime := gpsToUTC(gpsWeek, gpsSec)

	if (!start.IsZero() && utcTime.Before(start)) || (!end.IsZero() && utcTime.After(end)) {
		return false
	}
	return true
}

// gpsToUTC は、GPS週番号 (week) と週内の秒数 (sec) を受け取り、
// それに対応するUTC時刻を返します。
// GPS時刻は1980年1月6日を基準としており、この関数はその基準からの
// 経過時間を計算してUTC時刻を求めます。
func gpsToUTC(week int, sec float64) time.Time {
	gpsEpoch := time.Date(1980, 1, 6, 0, 0, 0, 0, time.UTC)
	return gpsEpoch.Add(time.Duration(week*7*24*3600+int(sec)) * time.Second)
}

// calculateGridStatsAllGrids は、方位角（0-360°）と仰角（0-90°）を
// 指定された方位角 (azGridSize) と仰角 (elGridSize) のグリッドサイズで分割し、
// 方位角方向は隣接グリッド1つ分（azGrid）、仰角方向は elGridExtend によりグリッドサイズを拡張し、
// 拡張グリッド内に入るrecordsの統計情報（外れ値除去後）を計算します。
// キーの命名規則は拡張前のグリッド下限・上限値を含めます。
//
// パラメータ:
//   - records: 統計情報を計算するための StatRecord のスライス。
//   - refAzGridSize: 方位角の基準グリッドサイズ（float64）。
//   - elGridSize: 仰角のグリッドサイズ（float64）。
//   - elGridExtend: 仰角方向の拡張サイズ（float64）。
//   - ddFlag: true の場合、二重差分（DD）用に位相・コード残差の平均・中央値の符号を反転する。
//
// 戻り値:
//   - GridStats のスライス。各グリッドの統計情報が含まれます。
func calculateGridStatsAllGrids(records []StatRecord, refAzGridSize float64, elGridSize float64, elGridExtend float64, ddFlag bool) []GridStats {
	refAzGrid := refAzGridSize
	elGrid := elGridSize

	// PRN/Freqごとにレコードを分類
	prnFreqMap := make(map[string][]StatRecord)
	for _, record := range records {
		pfKey := fmt.Sprintf("%s_%d", record.PRN, record.Freq)
		prnFreqMap[pfKey] = append(prnFreqMap[pfKey], record)
	}

	var gridStats []GridStats
	// グリッド分割
	for prnFreq, recs := range prnFreqMap {
		prnFreqParts := strings.Split(prnFreq, "_")
		prn := prnFreqParts[0]
		freq, _ := strconv.Atoi(prnFreqParts[1])

		// 事前にAzimuth/Elevationでソートしておく
		sort.Slice(recs, func(i, j int) bool {
			if recs[i].Azimuth == recs[j].Azimuth {
				return recs[i].Elevation < recs[j].Elevation
			}
			return recs[i].Azimuth < recs[j].Azimuth
		})

		// 仰角グリッド
		for el := 0.0; el < 90.0; el += elGrid {
			elMin := math.Round(el*10) / 10
			elMax := math.Round((el+elGrid)*10) / 10
			azGrid := refAzGrid / math.Cos(math.Pi*elMin/180) // 仰角に応じた方位角グリッドサイズ

			// 方位角グリッド
			for az := 0.0; az < 360.0; az += azGrid {
				azMin := math.Round(az*10) / 10
				azMax := math.Round((az+azGrid)*10) / 10

				// 対象グリッドに入るレコードの残差・SNR値を収集
				count := 0
				var phaseResVals []float64
				var codeResVals []float64
				var snrVals []float64

				// recsはソート済みなので、二分探索で範囲を絞る
				left := sort.Search(len(recs), func(i int) bool { return recs[i].Azimuth >= (azMin - azGrid) })
				right := sort.Search(len(recs), func(i int) bool { return recs[i].Azimuth >= (azMax + azGrid) })

				for i := left; i < right; i++ {
					r := recs[i]
					if r.Elevation >= (elMin-elGridExtend) && r.Elevation < (elMax+elGridExtend) {
						count++
						phaseResVals = append(phaseResVals, r.PhaseRes)
						codeResVals = append(codeResVals, r.CodeRes)
						snrVals = append(snrVals, float64(r.Snr))
					}
				}

				if count > 10 {
					// 外れ値除去
					phaseResVals = removeOutliers(phaseResVals, 3.5)
					codeResVals = removeOutliers(codeResVals, 3.5)
					snrVals = removeOutliers(snrVals, 3.5)
					count = len(phaseResVals)
				}

				if count > 0 {
					mean, median, stdDev := calculateStats(phaseResVals)
					codeMean, codeMedian, codeStdDev := calculateStats(codeResVals)
					snrMean, snrMedian, snrStdDev := calculateStats(snrVals)

					// DDフラグが立っている場合、位相・コード残差の平均・中央値の符号を反転する
					sign := 1.0
					if ddFlag {
						sign = -1.0
					}

					key := fmt.Sprintf("%s_L%d_%.1f_%.1f_%.1f_%.1f", prn, freq, azMin, azMax, elMin, elMax)
					gridStats = append(gridStats, GridStats{
						Key:        key,
						PRN:        prn,
						Freq:       freq,
						AzMin:      azMin,
						AzMax:      azMax,
						ElMin:      elMin,
						ElMax:      elMax,
						Mean:       sign * mean,
						Median:     sign * median,
						StdDev:     stdDev,
						CodeMean:   sign * codeMean,
						CodeMedian: sign * codeMedian,
						CodeStdDev: codeStdDev,
						SnrMean:    snrMean,
						SnrMedian:  snrMedian,
						SnrStdDev:  snrStdDev,
						Count:      count,
					})
				}
			}
		}
	}
	return gridStats
}

// calculateStats は、与えられた浮動小数点数のスライスに対して
// 平均 (mean)、中央値 (median)、および標準偏差 (stdDev) を計算します。
//
// パラメータ:
//   - values: 浮動小数点数のスライス。統計を計算する対象のデータ。
//
// 戻り値:
//   - mean: データの平均値。
//   - median: データの中央値。
//   - stdDev: データの標準偏差。
//
// 注意:
//   - 入力スライスが空の場合、すべての戻り値は 0 になります。
//   - 入力スライスはソートされるため、元の順序は変更されます。
func calculateStats(values []float64) (mean, median, stdDev float64) {
	if len(values) == 0 {
		return 0, 0, 0
	}

	sum := 0.0
	for _, v := range values {
		sum += v
	}
	mean = sum / float64(len(values))

	sort.Float64s(values)
	if len(values)%2 == 0 {
		median = (values[len(values)/2-1] + values[len(values)/2]) / 2
	} else {
		median = values[len(values)/2]
	}

	var variance float64
	for _, v := range values {
		variance += math.Pow(v-mean, 2)
	}
	stdDev = math.Sqrt(variance / float64(len(values)))

	return
}

// removeOutliers は、与えられた浮動小数点数のスライスに対して
// 修正Zスコアを計算して外れ値除去を行います。
//
// パラメータ:
//   - values: 浮動小数点数のスライス。
//   - threshold: 外れ値とみなす修正Zスコアの閾値（デフォルトは3.5）。
//
// 戻り値:
//   - values: 浮動小数点数のスライス。外れ値除去データ。
//
// 注意:
//   - 入力スライスが空の場合、すべての戻り値は 0 になります。
//   - 入力スライスはソートされるため、元の順序は変更されます。
func removeOutliers(values []float64, threshold float64) (removed []float64) {
	if len(values) == 0 {
		return nil
	}
	sort.Float64s(values)

	median := 0.0
	if len(values)%2 == 0 {
		median = (values[len(values)/2-1] + values[len(values)/2]) / 2
	} else {
		median = values[len(values)/2]
	}

	absDevs := make([]float64, len(values))
	for i, v := range values {
		absDevs[i] = math.Abs(v - median)
	}
	mad := 0.0
	if len(absDevs)%2 == 0 {
		mad = (absDevs[len(absDevs)/2-1] + absDevs[len(absDevs)/2]) / 2
	} else {
		mad = absDevs[len(absDevs)/2]
	}
	if mad == 0 {
		return values
	}

	for _, v := range values {
		modifiedZScore := 0.6745 * (v - median) / mad
		if math.Abs(modifiedZScore) <= threshold {
			removed = append(removed, v)
		}
	}
	return removed
}

// writeStackFile は、指定された出力パスに CSV ファイルを作成し、
// gridStats のデータをそのファイルに書き込む関数です。
//
// パラメータ:
//   - outputPath: 作成する CSV ファイルの出力先パス。
//   - gridStats: 書き込むデータのスライス。各 GridStats 構造体には
//     書き込むべき統計情報が含まれています。
//
// 戻り値:
//   - error: ファイルの作成や書き込み中にエラーが発生した場合に返されます。
//     正常に処理が完了した場合は nil を返します。
//
// この関数は、ヘッダー行を最初に書き込み、その後に gridStats の各要素を
// 行として CSV ファイルに書き込みます。
func writeStackFile(outputPath string, gridStats []GridStats) error {
	file, err := os.Create(outputPath)
	if err != nil {
		return err
	}
	defer file.Close()

	writer := csv.NewWriter(file)
	defer writer.Flush()

	// ヘッダの書き込み
	header := []string{"key", "prn", "freq", "az_min", "az_max", "el_min", "el_max", "mean", "median", "std", "code_mean", "code_median", "code_std", "snr_mean", "snr_median", "snr_std", "count"}
	if err := writer.Write(header); err != nil {
		return err
	}

	// データの書き込み
	for _, stat := range gridStats {
		row := []string{
			stat.Key,
			stat.PRN,
			strconv.Itoa(stat.Freq),
			fmt.Sprintf("%.6f", stat.AzMin),
			fmt.Sprintf("%.6f", stat.AzMax),
			fmt.Sprintf("%.6f", stat.ElMin),
			fmt.Sprintf("%.6f", stat.ElMax),
			fmt.Sprintf("%.6f", stat.Mean),
			fmt.Sprintf("%.6f", stat.Median),
			fmt.Sprintf("%.6f", stat.StdDev),
			fmt.Sprintf("%.6f", stat.CodeMean),
			fmt.Sprintf("%.6f", stat.CodeMedian),
			fmt.Sprintf("%.6f", stat.CodeStdDev),
			fmt.Sprintf("%.6f", stat.SnrMean),
			fmt.Sprintf("%.6f", stat.SnrMedian),
			fmt.Sprintf("%.6f", stat.SnrStdDev),
			strconv.Itoa(stat.Count),
		}
		if err := writer.Write(row); err != nil {
			return err
		}
	}

	return nil
}
