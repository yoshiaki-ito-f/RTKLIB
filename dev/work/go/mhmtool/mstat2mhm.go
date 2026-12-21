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
}

type GridStats struct {
    Key       string
    PRN       string
    Freq      int
    AzMin     float64
    AzMax     float64
    ElMin     float64
    ElMax     float64
    Mean      float64
    Median    float64
    StdDev    float64
    CodeMean      float64
    CodeMedian    float64
    CodeStdDev    float64
    Count     int
}

func main() {
    // コマンドライン引数の定義
    statPath := flag.String("statPath", "", "Stat file regex path(s), space-separated (required)")
    outputPath := flag.String("outputPath", "", "Output file path (required)")
    azGridSize := flag.Float64("azGridSize", 0, "Azimuth grid size (required)")
    elGridSize := flag.Float64("elGridSize", 0, "Elevation grid size (required)")
    azGridExtend := flag.Float64("azGridExtend", 0, "Azimuth grid extend (optional)")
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
    gridStats := calculateGridStatsAllGrids(records, *azGridSize, *elGridSize, *azGridExtend, *elGridExtend, *ddFlag)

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

        // 有効フラグが1でない場合はスキップ
        if row[9] != "1" {
            continue
        }

        // 必要なカラムをパース
        prn := row[3]
        freq, _ := strconv.Atoi(row[4])
        azimuth, _ := strconv.ParseFloat(row[5], 64)
        elevation, _ := strconv.ParseFloat(row[6], 64)
        codeRes, _ := strconv.ParseFloat(row[7], 64)
        phaseRes, _ := strconv.ParseFloat(row[8], 64)

        // 時間フィルタリング
        if !isWithinTimeRange(row, start, end) {
            continue
        }

        // // 残差が0の場合はスキップ
        // if math.Abs(phaseRes) < 1e-8 {
        //     continue
        // }

        records = append(records, StatRecord{prn, freq, azimuth, elevation, phaseRes, codeRes})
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

//
// calculateGridStats は、与えられた StatRecord のスライスを基に、指定された方位角 (azGridSize) と
// 仰角 (elGridSize) のグリッドサイズで統計情報を計算します。
// azGridExtend, elGridExtend によりグリッドサイズを拡張し、拡張グリッド内の統計情報を計算します。
// キーの命名規則は拡張前のグリッド下限・上限値を含めます。
// 
// パラメータ:
//   - records: 統計情報を計算するための StatRecord のスライス。
//   - azGridSize: 方位角のグリッドサイズ（float64）。
//   - elGridSize: 仰角のグリッドサイズ（float64）。
//   - azGridExtend: 方位角方向の拡張サイズ（float64）。
//   - elGridExtend: 仰角方向の拡張サイズ（float64）。
// 
// 戻り値:
//   - GridStats のスライス。各グリッドの統計情報が含まれます。
func calculateGridStats(records []StatRecord, azGridSize, elGridSize, azGridExtend, elGridExtend float64) []GridStats {
    azGrid := float64(azGridSize)
    elGrid := float64(elGridSize)
    azExtend := float64(azGridExtend)
    elExtend := float64(elGridExtend)

    // グリッドごとにレコードを事前に分類
    gridMap := make(map[string][]StatRecord)
    for _, record := range records {
        azMin := math.Floor(record.Azimuth/azGrid) * azGrid
        azMax := azMin + azGrid
        elMin := math.Floor(record.Elevation/elGrid) * elGrid
        elMax := elMin + elGrid
        key := fmt.Sprintf("%s_L%d_%.3f_%.3f_%.3f_%.3f", record.PRN, record.Freq, azMin, azMax, elMin, elMax)
        gridMap[key] = append(gridMap[key], record)
    }

    // PRN/Freqごとにレコードを分類（拡張探索用）
    prnFreqMap := make(map[string][]StatRecord)
    for _, record := range records {
        pfKey := fmt.Sprintf("%s_%d", record.PRN, record.Freq)
        prnFreqMap[pfKey] = append(prnFreqMap[pfKey], record)
    }

    var gridStats []GridStats
    for key := range gridMap {
        prn, freq, azMin, azMax, elMin, elMax := parseKey(key)
        // 拡張グリッド範囲
        azMinExt := azMin - azExtend
        azMaxExt := azMax + azExtend
        elMinExt := elMin - elExtend
        elMaxExt := elMax + elExtend

        pfKey := fmt.Sprintf("%s_%d", prn, freq)
        candidates := prnFreqMap[pfKey]

        var phaseRes []float64
        var codeRes []float64
        for _, record := range candidates {
            if record.Azimuth >= azMinExt && record.Azimuth < azMaxExt &&
                record.Elevation >= elMinExt && record.Elevation < elMaxExt {
                phaseRes = append(phaseRes, record.PhaseRes)
                codeRes = append(codeRes, record.CodeRes)
            }
        }

        mean, median, stdDev := calculateStats(phaseRes)
        codeMean, codeMedian, codeStdDev := calculateStats(codeRes)
        gridStats = append(gridStats, GridStats{
            Key:    key,
            PRN:    prn,
            Freq:   freq,
            AzMin:  azMin,
            AzMax:  azMax,
            ElMin:  elMin,
            ElMax:  elMax,
            Mean:   mean,
            Median: median,
            StdDev: stdDev,
            CodeMean:   codeMean,
            CodeMedian: codeMedian,
            CodeStdDev: codeStdDev,
            Count:  len(phaseRes),
        })
    }

    return gridStats
}

//
// calculateGridStatsAllGrids は、方位角（0-360°）と仰角（0-90°）を
// 指定された方位角 (azGridSize) と仰角 (elGridSize) のグリッドサイズで分割し、
// azGridExtend, elGridExtend によりグリッドサイズを拡張し、拡張グリッド内に入るrecordsの統計情報を計算します。
// キーの命名規則は拡張前のグリッド下限・上限値を含めます。
// 
// パラメータ:
//   - records: 統計情報を計算するための StatRecord のスライス。
//   - azGridSize: 方位角のグリッドサイズ（float64）。
//   - elGridSize: 仰角のグリッドサイズ（float64）。
//   - azGridExtend: 方位角方向の拡張サイズ（float64）。
//   - elGridExtend: 仰角方向の拡張サイズ（float64）。
// 
// 戻り値:
//   - GridStats のスライス。各グリッドの統計情報が含まれます。
func calculateGridStatsAllGrids(records []StatRecord, azGridSize, elGridSize, azGridExtend, elGridExtend float64, ddFlag bool) []GridStats {
    azGrid := azGridSize
    elGrid := elGridSize
    azExtend := azGridExtend
    elExtend := elGridExtend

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

        // recsの中で最小・最大のAzimuth/Elevationを確認
        minAz, maxAz := recs[0].Azimuth, recs[0].Azimuth
        minEl, maxEl := recs[0].Elevation, recs[0].Elevation
        for _, r := range recs {
            if r.Azimuth < minAz {
            minAz = r.Azimuth
            }
            if r.Azimuth > maxAz {
            maxAz = r.Azimuth
            }
            if r.Elevation < minEl {
            minEl = r.Elevation
            }
            if r.Elevation > maxEl {
            maxEl = r.Elevation
            }
        }

        // 方位角グリッド
        for az := minAz; az < maxAz; az += azGrid {
            azMin := math.Round(az*10) / 10
            azMax := math.Round((az+azGrid)*10) / 10
            azMinExt := azMin - azExtend
            azMaxExt := azMax + azExtend

            // 仰角グリッド
            for el := minEl; el < maxEl; el += elGrid {
                elMin := math.Round(el*10) / 10
                elMax := math.Round((el+elGrid)*10) / 10
                elMinExt := elMin - elExtend
                elMaxExt := elMax + elExtend

                // 必要な統計値のみを逐次計算（スライスを使わず集計）
                count := 0
                sumPhase := 0.0
                sumPhaseSq := 0.0
                sumCode := 0.0
                sumCodeSq := 0.0
                var phaseResVals []float64
                var codeResVals []float64

                // recsはソート済みなので、二分探索で範囲を絞る
                left := sort.Search(len(recs), func(i int) bool { return recs[i].Azimuth >= azMinExt })
                right := sort.Search(len(recs), func(i int) bool { return recs[i].Azimuth >= azMaxExt })

                for i := left; i < right; i++ {
                    r := recs[i]
                    if r.Elevation >= elMinExt && r.Elevation < elMaxExt {
                        count++
                        sumPhase += r.PhaseRes
                        sumPhaseSq += r.PhaseRes * r.PhaseRes
                        sumCode += r.CodeRes
                        sumCodeSq += r.CodeRes * r.CodeRes
                        phaseResVals = append(phaseResVals, r.PhaseRes)
                        codeResVals = append(codeResVals, r.CodeRes)
                    }
                }

                var mean, median, stdDev float64
                var codeMean, codeMedian, codeStdDev float64
                if count > 0 {
                    mean = sumPhase / float64(count)
                    codeMean = sumCode / float64(count)
                    if count > 1 {
                        stdDev = math.Sqrt((sumPhaseSq - float64(count)*mean*mean) / float64(count))
                        codeStdDev = math.Sqrt((sumCodeSq - float64(count)*codeMean*codeMean) / float64(count))
                    }
                    // 中央値のみスライスを使って計算
                    sort.Float64s(phaseResVals)
                    sort.Float64s(codeResVals)
                    if count%2 == 0 {
                        median = (phaseResVals[count/2-1] + phaseResVals[count/2]) / 2
                        codeMedian = (codeResVals[count/2-1] + codeResVals[count/2]) / 2
                    } else {
                        median = phaseResVals[count/2]
                        codeMedian = codeResVals[count/2]
                    }
					// DDフラグが立っている場合、位相・コード残差の平均・中央値の符号を反転する
					sign := 1.0
					if ddFlag {
						sign = -1.0
					}
                    key := fmt.Sprintf("%s_L%d_%.1f_%.1f_%.1f_%.1f", prn, freq, azMin, azMax, elMin, elMax)
                    gridStats = append(gridStats, GridStats{
                        Key:       key,
                        PRN:       prn,
                        Freq:      freq,
                        AzMin:     azMin,
                        AzMax:     azMax,
                        ElMin:     elMin,
                        ElMax:     elMax,
                        Mean:      sign * mean,
                        Median:    sign * median,
                        StdDev:    stdDev,
                        CodeMean:  sign * codeMean,
                        CodeMedian: sign * codeMedian,
                        CodeStdDev: codeStdDev,
                        Count:     count,
                    })
                }
            }
        }
    }
    return gridStats
}



// parseKey は、与えられたキー文字列を解析し、文字列と5つの値を返します。
// キー文字列はアンダースコア（_）で区切られた形式である必要があります。
// parts[0]: PRN（文字列）
// parts[1]: 周波数（"L"プレフィックスを除去して整数に変換）
// parts[2]: 方位角の最小値（float64→intに変換）
// parts[3]: 方位角の最大値（float64→intに変換）
// parts[4]: 仰角の最小値（float64→intに変換）
// parts[5]: 仰角の最大値（float64→intに変換）
// 
// 入力:
//   - key: アンダースコアで区切られた文字列
//
// 出力:
//   - prn: PRN（文字列）
//   - freq: 周波数（整数）
//   - azMin: 方位角の最小値（整数）
//   - azMax: 方位角の最大値（整数）
//   - elMin: 仰角の最小値（整数）
//   - elMax: 仰角の最大値（整数）
func parseKey(key string) (string, int, float64, float64, float64, float64) {
    parts := strings.Split(key, "_")
    prn := parts[0]
    freq, _ := strconv.Atoi(strings.TrimPrefix(parts[1], "L"))
    azMin, _ := strconv.ParseFloat(parts[2], 64)
    azMax, _ := strconv.ParseFloat(parts[3], 64)
    elMin, _ := strconv.ParseFloat(parts[4], 64)
    elMax, _ := strconv.ParseFloat(parts[5], 64)
    return prn, freq, azMin, azMax, elMin, elMax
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

// writeStackFile は、指定された出力パスに CSV ファイルを作成し、
// gridStats のデータをそのファイルに書き込む関数です。
// 
// パラメータ:
//   - outputPath: 作成する CSV ファイルの出力先パス。
//   - gridStats: 書き込むデータのスライス。各 GridStats 構造体には
//                書き込むべき統計情報が含まれています。
// 
// 戻り値:
//   - error: ファイルの作成や書き込み中にエラーが発生した場合に返されます。
//            正常に処理が完了した場合は nil を返します。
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
    header := []string{"key", "prn", "freq", "az_min", "az_max", "el_min", "el_max", "mean", "median", "std", "code_mean", "code_median", "code_std", "count"}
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
            strconv.Itoa(stat.Count),
        }
        if err := writer.Write(row); err != nil {
            return err
        }
    }

    return nil
}