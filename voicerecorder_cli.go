package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io/ioutil"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

type transcriptionState struct {
	Version                int     `json:"version"`
	AudioPath              string  `json:"audio_path"`
	TextPath               string  `json:"text_path"`
	StatePath              string  `json:"state_path"`
	Status                 string  `json:"status"`
	UpdatedAt              string  `json:"updated_at"`
	CheckpointOffset       float64 `json:"checkpoint_offset_seconds"`
	ChunkSeconds           int     `json:"chunk_seconds"`
	ChunkIndex             int     `json:"chunk_index"`
	ChunkStart             float64 `json:"chunk_start_seconds"`
	ChunkDuration          float64 `json:"chunk_duration_seconds"`
	Model                  string  `json:"model"`
	Language               string  `json:"language"`
	Temperature            float64 `json:"temperature"`
	BeamSize               int     `json:"beam_size"`
	Translate              bool    `json:"translate"`
	TextLength             int     `json:"text_length"`
	LastError              string  `json:"last_error,omitempty"`
	LastCompletedTimestamp string  `json:"last_completed_timestamp,omitempty"`
}

type transcribeOptions struct {
	filePath         string
	outPath          string
	statePath        string
	startOffset      float64
	resume           bool
	chunkSeconds     int
	model            string
	language         string
	temperature      float64
	beamSize         int
	prompt           string
	translate        bool
	device           string
	chunkTimeoutRaw  string
	chunkTimeoutSec  int
	chunkTimeoutAuto bool
	chunkTimeoutNone bool
	retries          int
	pythonBin        string
}

type tuiState struct {
	currentFile        string
	recordDevice       string
	recordQuality      string
	recordSampleRate   int
	recordChannels     int
	playFrom           string
	transcribeFrom     string
	transcribeModel    string
	transcribeLanguage string
	transcribeChunk    int
	transcribeTimeout  string
	transcribeBeam     int
	transcribeTemp     float64
	transcribePrompt   string
	transcribePython   string
}

func main() {
	if len(os.Args) < 2 {
		printUsage()
		os.Exit(1)
	}

	var err error
	switch os.Args[1] {
	case "tui":
		err = runTUI()
	case "devices":
		err = runDevices()
	case "record":
		err = runRecord(os.Args[2:])
	case "play":
		err = runPlay(os.Args[2:])
	case "transcribe":
		err = runTranscribe(os.Args[2:])
	case "help", "-h", "--help":
		printUsage()
		return
	default:
		err = fmt.Errorf("unknown command: %s", os.Args[1])
	}

	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %s\n", err.Error())
		os.Exit(1)
	}
}

func printUsage() {
	fmt.Println("VoiceRecorder CLI (Go)")
	fmt.Println("")
	fmt.Println("Usage:")
	fmt.Println("  voicerecorder_cli tui")
	fmt.Println("  voicerecorder_cli devices")
	fmt.Println("  voicerecorder_cli record [options]")
	fmt.Println("  voicerecorder_cli play -file <audio> [-from HH:MM:SS]")
	fmt.Println("  voicerecorder_cli transcribe -file <audio> [options]")
	fmt.Println("")
	fmt.Println("Examples:")
	fmt.Println("  voicerecorder_cli tui")
	fmt.Println("  voicerecorder_cli devices")
	fmt.Println("  voicerecorder_cli record -out note.wav")
	fmt.Println("  voicerecorder_cli play -file note.wav -from 00:45")
	fmt.Println("  voicerecorder_cli transcribe -file note.wav -resume")
	fmt.Println("  voicerecorder_cli transcribe -file lecture.mp3 -model large -language ru -chunk 180")
	fmt.Println("  voicerecorder_cli transcribe -file lecture.mp3 -chunk-timeout auto")
}

func runTUI() error {
	reader := bufio.NewReader(os.Stdin)
	state := defaultTUIState()

	for {
		printTUIHeader(state)
		fmt.Println("1. Set current audio file")
		fmt.Println("2. List/select recording device")
		fmt.Println("3. Record audio")
		fmt.Println("4. Play current file from timestamp")
		fmt.Println("5. Transcribe current file")
		fmt.Println("6. Resume transcription from checkpoint")
		fmt.Println("7. Show checkpoint info")
		fmt.Println("8. Help")
		fmt.Println("0. Exit")
		fmt.Println("")

		choice, err := promptLine(reader, "Choose action", "")
		if err != nil {
			return err
		}

		if choice == "0" || strings.EqualFold(choice, "q") || strings.EqualFold(choice, "quit") || strings.EqualFold(choice, "exit") {
			fmt.Println("Bye.")
			return nil
		}

		err = nil
		switch choice {
		case "1":
			err = tuiSetCurrentFile(reader, &state)
		case "2":
			err = tuiSelectDevice(reader, &state)
		case "3":
			err = tuiRecord(reader, &state)
		case "4":
			err = tuiPlay(reader, &state)
		case "5":
			err = tuiTranscribe(reader, &state, false)
		case "6":
			err = tuiTranscribe(reader, &state, true)
		case "7":
			err = tuiShowCheckpoint(reader, state)
		case "8":
			printTUIHelp()
			err = waitForEnter(reader)
		default:
			fmt.Printf("Unknown menu item: %s\n", choice)
			err = waitForEnter(reader)
		}

		if err != nil {
			fmt.Printf("\nAction failed: %s\n", err.Error())
			if waitErr := waitForEnter(reader); waitErr != nil {
				return waitErr
			}
		}
	}
}

func defaultTUIState() tuiState {
	return tuiState{
		recordQuality:      "max",
		recordSampleRate:   44100,
		recordChannels:     1,
		playFrom:           "00:00",
		transcribeFrom:     "00:00",
		transcribeModel:    "large",
		transcribeLanguage: "ru",
		transcribeChunk:    180,
		transcribeTimeout:  "auto",
		transcribeBeam:     5,
		transcribeTemp:     0.0,
		transcribePython:   "python",
	}
}

func printTUIHeader(state tuiState) {
	fmt.Println("")
	fmt.Println("================================================================")
	fmt.Println("VoiceRecorder TUI")
	fmt.Println("================================================================")
	if state.currentFile != "" {
		fmt.Printf("Current file: %s\n", state.currentFile)
	} else {
		fmt.Println("Current file: <not selected>")
	}
	if state.recordDevice != "" {
		fmt.Printf("Record device: %s\n", state.recordDevice)
	} else {
		fmt.Println("Record device: <auto>")
	}
	checkpointText := checkpointSummaryText(state.currentFile)
	fmt.Printf("Checkpoint: %s\n", checkpointText)
	fmt.Println("")
}

func tuiSetCurrentFile(reader *bufio.Reader, state *tuiState) error {
	value, err := promptAudioFilePath(reader, state.currentFile)
	if err != nil {
		return err
	}
	value = stripOuterQuotes(strings.TrimSpace(value))
	if value == "" {
		state.currentFile = ""
		return nil
	}
	filePath, err := requireFile(value)
	if err != nil {
		return err
	}
	state.currentFile = filePath
	return nil
}

func tuiSelectDevice(reader *bufio.Reader, state *tuiState) error {
	devices, err := listAudioDevices()
	if err != nil {
		return err
	}
	if len(devices) == 0 {
		fmt.Println("No audio devices found.")
		return waitForEnter(reader)
	}

	fmt.Println("")
	fmt.Println("Available audio capture devices:")
	for i := 0; i < len(devices); i++ {
		marker := " "
		if devices[i] == state.recordDevice {
			marker = "*"
		}
		fmt.Printf("  %s %d. %s\n", marker, i+1, devices[i])
	}
	fmt.Println("")
	choice, err := promptLine(reader, "Pick device number (blank keeps current)", "")
	if err != nil {
		return err
	}
	if strings.TrimSpace(choice) == "" {
		return nil
	}
	index, err := strconv.Atoi(choice)
	if err != nil {
		return err
	}
	if index < 1 || index > len(devices) {
		return errors.New("device index out of range")
	}
	state.recordDevice = devices[index-1]
	return nil
}

func tuiRecord(reader *bufio.Reader, state *tuiState) error {
	defaultOut := defaultRecordingPath(".wav")
	if state.currentFile != "" {
		defaultOut = filepath.Join(filepath.Dir(state.currentFile), filepath.Base(defaultOut))
	}

	outPath, err := promptLine(reader, "Output audio file", defaultOut)
	if err != nil {
		return err
	}
	outPath = stripOuterQuotes(strings.TrimSpace(outPath))
	if outPath == "" {
		return errors.New("output path is required")
	}

	durationText, err := promptLine(reader, "Duration seconds (0 = stop by Enter)", "0")
	if err != nil {
		return err
	}
	durationValue, err := strconv.Atoi(strings.TrimSpace(durationText))
	if err != nil {
		return err
	}

	qualityValue, err := promptLine(reader, "Quality low|standard|high|max", state.recordQuality)
	if err != nil {
		return err
	}
	if strings.TrimSpace(qualityValue) == "" {
		qualityValue = state.recordQuality
	}
	state.recordQuality = strings.ToLower(strings.TrimSpace(qualityValue))

	args := []string{
		"-out", outPath,
		"-sample-rate", strconv.Itoa(state.recordSampleRate),
		"-channels", strconv.Itoa(state.recordChannels),
		"-quality", state.recordQuality,
	}
	if state.recordDevice != "" {
		args = append(args, "-device", state.recordDevice)
	}
	if durationValue > 0 {
		args = append(args, "-duration", strconv.Itoa(durationValue))
	}

	if err := runRecord(args); err != nil {
		return err
	}
	absPath, err := filepath.Abs(outPath)
	if err == nil {
		state.currentFile = absPath
	}
	return waitForEnter(reader)
}

func tuiPlay(reader *bufio.Reader, state *tuiState) error {
	filePath, err := ensureCurrentFile(reader, state)
	if err != nil {
		return err
	}

	defaultFrom := state.playFrom
	if defaultFrom == "" || defaultFrom == "00:00" {
		if checkpoint, ok := checkpointForFile(filePath); ok && checkpoint.CheckpointOffset > 0 {
			defaultFrom = formatClock(checkpoint.CheckpointOffset)
		}
	}
	if defaultFrom == "" {
		defaultFrom = "00:00"
	}

	fromValue, err := promptLine(reader, "Play from timestamp", defaultFrom)
	if err != nil {
		return err
	}
	state.playFrom = strings.TrimSpace(fromValue)
	if state.playFrom == "" {
		state.playFrom = "00:00"
	}

	if err := runPlay([]string{"-file", filePath, "-from", state.playFrom}); err != nil {
		return err
	}
	return waitForEnter(reader)
}

func tuiTranscribe(reader *bufio.Reader, state *tuiState, resume bool) error {
	filePath, err := ensureCurrentFile(reader, state)
	if err != nil {
		return err
	}

	fromDefault := state.transcribeFrom
	if resume {
		if checkpoint, ok := checkpointForFile(filePath); ok && checkpoint.CheckpointOffset > 0 {
			fromDefault = formatClock(checkpoint.CheckpointOffset)
		}
	}
	if fromDefault == "" {
		fromDefault = "00:00"
	}

	fromValue, err := promptLine(reader, "Start timestamp", fromDefault)
	if err != nil {
		return err
	}
	if strings.TrimSpace(fromValue) == "" {
		fromValue = fromDefault
	}
	state.transcribeFrom = strings.TrimSpace(fromValue)

	modelValue, err := promptLine(reader, "Whisper model", state.transcribeModel)
	if err != nil {
		return err
	}
	if strings.TrimSpace(modelValue) != "" {
		state.transcribeModel = strings.TrimSpace(modelValue)
	}

	langValue, err := promptLine(reader, "Language", state.transcribeLanguage)
	if err != nil {
		return err
	}
	if strings.TrimSpace(langValue) != "" {
		state.transcribeLanguage = strings.TrimSpace(langValue)
	}

	chunkValue, err := promptLine(reader, "Chunk seconds", strconv.Itoa(state.transcribeChunk))
	if err != nil {
		return err
	}
	if strings.TrimSpace(chunkValue) != "" {
		chunkInt, convErr := strconv.Atoi(strings.TrimSpace(chunkValue))
		if convErr != nil {
			return convErr
		}
		state.transcribeChunk = chunkInt
	}

	timeoutValue, err := promptLine(reader, "Chunk timeout (auto | none | seconds)", state.transcribeTimeout)
	if err != nil {
		return err
	}
	if strings.TrimSpace(timeoutValue) != "" {
		if _, _, _, convErr := parseChunkTimeoutSpec(timeoutValue); convErr != nil {
			return convErr
		}
		state.transcribeTimeout = strings.TrimSpace(timeoutValue)
	}

	args := []string{
		"-file", filePath,
		"-from", state.transcribeFrom,
		"-model", state.transcribeModel,
		"-language", state.transcribeLanguage,
		"-chunk", strconv.Itoa(state.transcribeChunk),
		"-chunk-timeout", state.transcribeTimeout,
		"-beam", strconv.Itoa(state.transcribeBeam),
		"-temperature", fmt.Sprintf("%g", state.transcribeTemp),
		"-python", state.transcribePython,
	}
	if state.transcribePrompt != "" {
		args = append(args, "-prompt", state.transcribePrompt)
	}
	if resume {
		args = append(args, "-resume")
	}

	if err := runTranscribe(args); err != nil {
		return err
	}
	return waitForEnter(reader)
}

func tuiShowCheckpoint(reader *bufio.Reader, state tuiState) error {
	if state.currentFile == "" {
		fmt.Println("Current file is not set.")
		return waitForEnter(reader)
	}
	checkpoint, ok := checkpointForFile(state.currentFile)
	if !ok {
		fmt.Println("No checkpoint file found.")
		return waitForEnter(reader)
	}

	fmt.Println("")
	fmt.Printf("Audio: %s\n", checkpoint.AudioPath)
	fmt.Printf("Text: %s\n", checkpoint.TextPath)
	fmt.Printf("State: %s\n", checkpoint.StatePath)
	fmt.Printf("Status: %s\n", checkpoint.Status)
	fmt.Printf("Checkpoint: %s\n", formatClock(checkpoint.CheckpointOffset))
	fmt.Printf("Chunk: %d\n", checkpoint.ChunkIndex)
	fmt.Printf("Model: %s\n", checkpoint.Model)
	fmt.Printf("Language: %s\n", checkpoint.Language)
	fmt.Printf("Updated: %s\n", checkpoint.UpdatedAt)
	if checkpoint.LastError != "" {
		fmt.Printf("Last error: %s\n", checkpoint.LastError)
	}
	return waitForEnter(reader)
}

func printTUIHelp() {
	fmt.Println("")
	fmt.Println("TUI tips:")
	fmt.Println("  - Set a current file once, then reuse it for play/transcribe.")
	fmt.Println("  - In 'Audio file path', press Enter to open the Explorer file dialog.")
	fmt.Println("  - 'Resume transcription' uses the saved .transcription_state.json file.")
	fmt.Println("  - 'Play current file' can start from any timestamp like 00:45 or 01:02:30.")
	fmt.Println("  - Recording uses ffmpeg DirectShow input and saves to the extension you choose.")
	fmt.Println("  - Transcription saves both <audio>.txt and <audio>.transcription_state.json after each chunk.")
	fmt.Println("  - Chunk timeout accepts auto, none, 0, or a custom number of seconds.")
	fmt.Println("")
}

func ensureCurrentFile(reader *bufio.Reader, state *tuiState) (string, error) {
	if state.currentFile != "" {
		return state.currentFile, nil
	}
	fmt.Println("Current file is not set.")
	if err := tuiSetCurrentFile(reader, state); err != nil {
		return "", err
	}
	if state.currentFile == "" {
		return "", errors.New("current file is not set")
	}
	return state.currentFile, nil
}

func checkpointForFile(filePath string) (transcriptionState, bool) {
	var empty transcriptionState
	if strings.TrimSpace(filePath) == "" {
		return empty, false
	}
	statePath := replaceExt(filePath, ".transcription_state.json")
	state, err := readState(statePath)
	if err != nil {
		return empty, false
	}
	return state, true
}

func checkpointSummaryText(filePath string) string {
	checkpoint, ok := checkpointForFile(filePath)
	if !ok {
		return "<none>"
	}
	label := formatClock(checkpoint.CheckpointOffset)
	if checkpoint.Status == "" {
		return label
	}
	return checkpoint.Status + " @ " + label
}

func promptLine(reader *bufio.Reader, label string, defaultValue string) (string, error) {
	if defaultValue != "" {
		fmt.Printf("%s [%s]: ", label, defaultValue)
	} else {
		fmt.Printf("%s: ", label)
	}
	line, err := reader.ReadString('\n')
	if err != nil {
		return "", err
	}
	line = strings.TrimRight(line, "\r\n")
	if strings.TrimSpace(line) == "" {
		return defaultValue, nil
	}
	return line, nil
}

func promptAudioFilePath(reader *bufio.Reader, currentValue string) (string, error) {
	fmt.Println("")
	if currentValue != "" {
		fmt.Printf("Audio file path [%s]\n", currentValue)
		fmt.Print("Press Enter for Explorer dialog, type a path, or 'clear' to reset: ")
	} else {
		fmt.Println("Audio file path")
		fmt.Print("Press Enter for Explorer dialog or type a path: ")
	}

	line, err := reader.ReadString('\n')
	if err != nil {
		return "", err
	}
	line = strings.TrimSpace(strings.TrimRight(line, "\r\n"))
	lower := strings.ToLower(line)

	if line == "" {
		selected, browseErr := openAudioFileDialog(currentValue)
		if browseErr != nil {
			if browseErr.Error() == "file selection canceled" {
				return currentValue, nil
			}
			return "", browseErr
		}
		return selected, nil
	}
	if lower == "clear" || line == "." {
		return "", nil
	}
	if lower == "browse" || lower == "explorer" || line == "..." {
		selected, browseErr := openAudioFileDialog(currentValue)
		if browseErr != nil {
			if browseErr.Error() == "file selection canceled" {
				return currentValue, nil
			}
			return "", browseErr
		}
		return selected, nil
	}
	return line, nil
}

func openAudioFileDialog(initialPath string) (string, error) {
	if _, err := exec.LookPath("powershell"); err != nil {
		return "", errors.New("powershell is required for the Explorer file dialog")
	}

	script := `
$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding
Add-Type -AssemblyName System.Windows.Forms
$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Filter = "Media Files (*.wav;*.mp3;*.m4a;*.flac;*.ogg;*.opus;*.aac;*.mp4;*.mov;*.mkv;*.webm;*.avi)|*.wav;*.mp3;*.m4a;*.flac;*.ogg;*.opus;*.aac;*.mp4;*.mov;*.mkv;*.webm;*.avi|All Files (*.*)|*.*"
$dlg.Multiselect = $false
$dlg.CheckFileExists = $true
$dlg.CheckPathExists = $true
$initial = $args[0]
if ($initial) {
    if (Test-Path -LiteralPath $initial) {
        $item = Get-Item -LiteralPath $initial
        if ($item.PSIsContainer) {
            $dlg.InitialDirectory = $item.FullName
        } else {
            $dlg.InitialDirectory = $item.DirectoryName
            $dlg.FileName = $item.Name
        }
    } else {
        $parent = Split-Path -Parent $initial
        if ($parent -and (Test-Path -LiteralPath $parent)) {
            $dlg.InitialDirectory = $parent
        }
    }
}
if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
    [Console]::Write($dlg.FileName)
}
`

	cmd := exec.Command("powershell", "-NoProfile", "-STA", "-Command", script, initialPath)
	output, err := cmd.Output()
	if err != nil {
		return "", err
	}
	selected := strings.TrimSpace(string(output))
	if selected == "" {
		return "", errors.New("file selection canceled")
	}
	return selected, nil
}

func waitForEnter(reader *bufio.Reader) error {
	fmt.Print("\nPress Enter to continue...")
	_, err := reader.ReadString('\n')
	return err
}

func runDevices() error {
	devices, err := listAudioDevices()
	if err != nil {
		return err
	}
	if len(devices) == 0 {
		fmt.Println("No audio capture devices found.")
		return nil
	}
	fmt.Println("Audio capture devices:")
	for i := 0; i < len(devices); i++ {
		fmt.Printf("  %d. %s\n", i+1, devices[i])
	}
	return nil
}

func runRecord(args []string) error {
	fs := flag.NewFlagSet("record", flag.ContinueOnError)
	fs.SetOutput(ioutil.Discard)

	deviceFlag := fs.String("device", "", "DirectShow audio device name")
	outFlag := fs.String("out", "", "Output file path")
	sampleRateFlag := fs.Int("sample-rate", 44100, "Sample rate")
	channelsFlag := fs.Int("channels", 1, "Channel count")
	durationFlag := fs.Int("duration", 0, "Duration in seconds (0 = press Enter to stop)")
	qualityFlag := fs.String("quality", "max", "Output quality: low|standard|high|max")

	if err := fs.Parse(args); err != nil {
		return err
	}

	if err := requireBinary("ffmpeg"); err != nil {
		return err
	}

	deviceName := strings.TrimSpace(*deviceFlag)
	if deviceName == "" {
		devices, err := listAudioDevices()
		if err != nil {
			return err
		}
		if len(devices) == 0 {
			return errors.New("no audio capture devices found")
		}
		deviceName = devices[0]
	}

	outPath := strings.TrimSpace(*outFlag)
	if outPath == "" {
		outPath = defaultRecordingPath(".wav")
	}
	absOut, err := filepath.Abs(outPath)
	if err != nil {
		return err
	}
	if err := ensureDir(filepath.Dir(absOut)); err != nil {
		return err
	}

	ffmpegArgs := []string{
		"-hide_banner",
		"-y",
		"-f", "dshow",
		"-i", "audio=" + deviceName,
		"-ac", strconv.Itoa(*channelsFlag),
		"-ar", strconv.Itoa(*sampleRateFlag),
	}
	ffmpegArgs = append(ffmpegArgs, buildEncodeArgs(strings.ToLower(filepath.Ext(absOut)), strings.ToLower(strings.TrimSpace(*qualityFlag)))...)
	ffmpegArgs = append(ffmpegArgs, absOut)

	cmd := exec.Command("ffmpeg", ffmpegArgs...)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr

	fmt.Printf("Recording from: %s\n", deviceName)
	fmt.Printf("Output file: %s\n", absOut)

	if err := cmd.Start(); err != nil {
		return err
	}

	done := make(chan error, 1)
	go func() {
		done <- cmd.Wait()
	}()

	if *durationFlag > 0 {
		fmt.Printf("Recording for %d seconds...\n", *durationFlag)
		time.Sleep(time.Duration(*durationFlag) * time.Second)
	} else {
		fmt.Println("Press Enter to stop recording.")
		reader := bufio.NewReader(os.Stdin)
		_, _ = reader.ReadString('\n')
	}

	_, _ = stdin.Write([]byte("q\n"))
	_ = stdin.Close()

	waitErr := <-done
	if waitErr != nil {
		return waitErr
	}

	fmt.Printf("Saved: %s\n", absOut)
	return nil
}

func runPlay(args []string) error {
	fs := flag.NewFlagSet("play", flag.ContinueOnError)
	fs.SetOutput(ioutil.Discard)

	fileFlag := fs.String("file", "", "Audio file path")
	fromFlag := fs.String("from", "00:00", "Start timestamp")

	if err := fs.Parse(args); err != nil {
		return err
	}

	if err := requireBinary("ffplay"); err != nil {
		return err
	}

	filePath, err := requireFile(*fileFlag)
	if err != nil {
		return err
	}
	startSeconds, err := parseClock(*fromFlag)
	if err != nil {
		return err
	}

	ffplayArgs := []string{
		"-hide_banner",
		"-autoexit",
		"-nodisp",
		"-ss", formatSecondsForCLI(startSeconds),
		filePath,
	}

	fmt.Printf("Playing: %s\n", filePath)
	fmt.Printf("From: %s\n", formatClock(startSeconds))

	cmd := exec.Command("ffplay", ffplayArgs...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func runTranscribe(args []string) error {
	fs := flag.NewFlagSet("transcribe", flag.ContinueOnError)
	fs.SetOutput(ioutil.Discard)

	fileFlag := fs.String("file", "", "Audio file path")
	outFlag := fs.String("out", "", "Output text path")
	stateFlag := fs.String("state", "", "State file path")
	fromFlag := fs.String("from", "00:00", "Start timestamp")
	resumeFlag := fs.Bool("resume", false, "Resume from checkpoint if state file exists")
	chunkFlag := fs.Int("chunk", 180, "Chunk duration in seconds")
	modelFlag := fs.String("model", "large", "Whisper model")
	languageFlag := fs.String("language", "ru", "Whisper language")
	temperatureFlag := fs.Float64("temperature", 0.0, "Whisper temperature")
	beamFlag := fs.Int("beam", 5, "Whisper beam size")
	promptFlag := fs.String("prompt", "", "Initial prompt")
	translateFlag := fs.Bool("translate", false, "Translate to English")
	deviceFlag := fs.String("device", "", "Whisper device: cpu|cuda")
	timeoutFlag := fs.String("chunk-timeout", "auto", "Chunk timeout: auto | none | seconds")
	retriesFlag := fs.Int("retries", 1, "Retry count per chunk")
	pythonFlag := fs.String("python", "python", "Python executable")

	if err := fs.Parse(args); err != nil {
		return err
	}

	if err := requireBinary("ffmpeg"); err != nil {
		return err
	}
	if err := requireBinary("ffprobe"); err != nil {
		return err
	}
	if _, err := exec.LookPath(*pythonFlag); err != nil {
		return fmt.Errorf("python executable not found: %s", *pythonFlag)
	}

	filePath, err := requireFile(*fileFlag)
	if err != nil {
		return err
	}

	startOffset, err := parseClock(*fromFlag)
	if err != nil {
		return err
	}

	outPath := strings.TrimSpace(*outFlag)
	if outPath == "" {
		outPath = replaceExt(filePath, ".txt")
	}
	statePath := strings.TrimSpace(*stateFlag)
	if statePath == "" {
		statePath = replaceExt(filePath, ".transcription_state.json")
	}

	timeoutRaw, timeoutAuto, timeoutNone, timeoutErr := parseChunkTimeoutSpec(*timeoutFlag)
	if timeoutErr != nil {
		return timeoutErr
	}

	opts := transcribeOptions{
		filePath:         filePath,
		outPath:          outPath,
		statePath:        statePath,
		startOffset:      startOffset,
		resume:           *resumeFlag,
		chunkSeconds:     *chunkFlag,
		model:            strings.TrimSpace(*modelFlag),
		language:         strings.TrimSpace(*languageFlag),
		temperature:      *temperatureFlag,
		beamSize:         *beamFlag,
		prompt:           strings.TrimSpace(*promptFlag),
		translate:        *translateFlag,
		device:           strings.TrimSpace(*deviceFlag),
		chunkTimeoutRaw:  timeoutRaw,
		chunkTimeoutAuto: timeoutAuto,
		chunkTimeoutNone: timeoutNone,
		retries:          *retriesFlag,
		pythonBin:        strings.TrimSpace(*pythonFlag),
	}

	if opts.chunkSeconds <= 0 {
		return errors.New("chunk must be > 0")
	}
	if opts.retries < 1 {
		opts.retries = 1
	}

	return transcribeFile(opts)
}

func transcribeFile(opts transcribeOptions) error {
	duration, err := probeDuration(opts.filePath)
	if err != nil {
		return err
	}
	if duration <= 0 {
		return errors.New("audio duration is zero")
	}

	textPath, err := filepath.Abs(opts.outPath)
	if err != nil {
		return err
	}
	statePath, err := filepath.Abs(opts.statePath)
	if err != nil {
		return err
	}
	if err := ensureDir(filepath.Dir(textPath)); err != nil {
		return err
	}
	if err := ensureDir(filepath.Dir(statePath)); err != nil {
		return err
	}

	startOffset := opts.startOffset
	accumulated := ""
	if opts.resume {
		state, stateErr := readState(statePath)
		if stateErr == nil {
			if state.CheckpointOffset > startOffset {
				startOffset = state.CheckpointOffset
			}
		}
		if existing, readErr := readTextIfExists(textPath); readErr == nil {
			accumulated = strings.TrimSpace(existing)
		}
	}

	if startOffset >= duration {
		return errors.New("start offset is beyond audio duration")
	}

	totalChunks := int(math.Ceil((duration - startOffset) / float64(opts.chunkSeconds)))
	if totalChunks < 1 {
		totalChunks = 1
	}

	fmt.Printf("Transcribing: %s\n", opts.filePath)
	fmt.Printf("Output text: %s\n", textPath)
	fmt.Printf("State file: %s\n", statePath)
	fmt.Printf("Start offset: %s\n", formatClock(startOffset))
	fmt.Printf("Chunk size: %d sec\n", opts.chunkSeconds)
	var timeoutLabel string
	opts.chunkTimeoutSec, timeoutLabel = resolveChunkTimeout(opts)
	fmt.Printf("Chunk timeout: %s\n", timeoutLabel)

	currentOffset := startOffset
	chunkIndex := 0
	for currentOffset < duration {
		chunkDuration := math.Min(float64(opts.chunkSeconds), duration-currentOffset)
		if chunkDuration <= 0 {
			break
		}

		chunkIndex++
		fmt.Printf("\nChunk %d/%d at %s (%0.fs)\n", chunkIndex, totalChunks, formatClock(currentOffset), chunkDuration)

		tempDir, err := ioutil.TempDir("", "voicerecorder_chunk_")
		if err != nil {
			writeState(statePath, buildState(opts, textPath, statePath, accumulated, "error", currentOffset, chunkIndex, currentOffset, chunkDuration, err.Error()))
			return err
		}

		chunkPath := filepath.Join(tempDir, fmt.Sprintf("chunk_%04d.wav", chunkIndex))
		extractErr := extractChunk(opts.filePath, chunkPath, currentOffset, chunkDuration)
		if extractErr != nil {
			cleanupTempDir(tempDir)
			writeState(statePath, buildState(opts, textPath, statePath, accumulated, "error", currentOffset, chunkIndex, currentOffset, chunkDuration, extractErr.Error()))
			return extractErr
		}

		var chunkText string
		var transcribeErr error
		for attempt := 1; attempt <= opts.retries; attempt++ {
			chunkText, transcribeErr = transcribeChunk(opts, chunkPath, tempDir, accumulated)
			if transcribeErr == nil {
				break
			}
			fmt.Printf("  attempt %d/%d failed: %s\n", attempt, opts.retries, transcribeErr.Error())
			if attempt < opts.retries {
				time.Sleep(2 * time.Second)
			}
		}

		cleanupTempDir(tempDir)
		if transcribeErr != nil {
			status := "error"
			if strings.Contains(strings.ToLower(transcribeErr.Error()), "timeout") {
				status = "timeout"
			}
			writeState(statePath, buildState(opts, textPath, statePath, accumulated, status, currentOffset, chunkIndex, currentOffset, chunkDuration, transcribeErr.Error()))
			return transcribeErr
		}

		chunkText = strings.TrimSpace(chunkText)
		if chunkText != "" {
			entry := fmt.Sprintf("[%s] %s", formatClock(currentOffset), normalizeWhitespace(chunkText))
			if accumulated != "" {
				accumulated += "\n\n"
			}
			accumulated += entry
			fmt.Println(entry)
		} else {
			fmt.Println("[empty chunk]")
		}

		nextOffset := currentOffset + chunkDuration
		if err := ioutil.WriteFile(textPath, []byte(accumulated), 0644); err != nil {
			writeState(statePath, buildState(opts, textPath, statePath, accumulated, "error", currentOffset, chunkIndex, currentOffset, chunkDuration, err.Error()))
			return err
		}

		state := buildState(opts, textPath, statePath, accumulated, "running", nextOffset, chunkIndex, currentOffset, chunkDuration, "")
		if err := writeState(statePath, state); err != nil {
			return err
		}
		currentOffset = nextOffset
	}

	finalState := buildState(opts, textPath, statePath, accumulated, "finished", duration, chunkIndex, currentOffset, 0.0, "")
	if err := writeState(statePath, finalState); err != nil {
		return err
	}
	fmt.Printf("\nFinished. Text saved to: %s\n", textPath)
	return nil
}

func transcribeChunk(opts transcribeOptions, chunkPath string, tempDir string, accumulated string) (string, error) {
	outputBase := replaceExt(filepath.Base(chunkPath), ".txt")
	outputPath := filepath.Join(tempDir, outputBase)

	args := []string{
		"-m", "whisper",
		chunkPath,
		"--output_dir", tempDir,
		"--output_format", "txt",
		"--verbose", "False",
		"--model", opts.model,
		"--temperature", fmt.Sprintf("%g", opts.temperature),
		"--beam_size", strconv.Itoa(opts.beamSize),
		"--condition_on_previous_text", "False",
		"--fp16", "False",
	}
	if opts.language != "" && strings.ToLower(opts.language) != "auto" {
		args = append(args, "--language", opts.language)
	}
	if opts.device != "" {
		args = append(args, "--device", opts.device)
	}
	if opts.translate {
		args = append(args, "--task", "translate")
	} else {
		args = append(args, "--task", "transcribe")
	}

	prompt := strings.TrimSpace(opts.prompt)
	if accumulated != "" {
		tail := accumulated
		if len(tail) > 500 {
			tail = tail[len(tail)-500:]
		}
		if prompt != "" {
			prompt = prompt + "\n" + tail
		} else {
			prompt = tail
		}
	}
	if prompt != "" {
		args = append(args, "--initial_prompt", prompt)
	}

	output, timedOut, err := runCommandWithTimeout(opts.chunkTimeoutSec, opts.pythonBin, args, append(os.Environ(), "PYTHONIOENCODING=utf-8"))
	if timedOut {
		return "", fmt.Errorf("chunk timeout after %d seconds", opts.chunkTimeoutSec)
	}
	if err != nil {
		return "", fmt.Errorf("whisper failed: %s", trimOutput(output))
	}

	data, readErr := ioutil.ReadFile(outputPath)
	if readErr != nil {
		return "", fmt.Errorf("unable to read whisper output: %s", readErr.Error())
	}
	return string(data), nil
}

func extractChunk(filePath string, outPath string, startSeconds float64, durationSeconds float64) error {
	args := []string{
		"-hide_banner",
		"-y",
		"-ss", formatSecondsForCLI(startSeconds),
		"-i", filePath,
		"-t", formatSecondsForCLI(durationSeconds),
		"-ar", "16000",
		"-ac", "1",
		"-c:a", "pcm_s16le",
		outPath,
	}
	output, timedOut, err := runCommandWithTimeout(300, "ffmpeg", args, nil)
	if timedOut {
		return errors.New("ffmpeg chunk extraction timeout")
	}
	if err != nil {
		return fmt.Errorf("ffmpeg chunk extraction failed: %s", trimOutput(output))
	}
	return nil
}

func probeDuration(filePath string) (float64, error) {
	args := []string{
		"-v", "quiet",
		"-show_entries", "format=duration",
		"-of", "default=noprint_wrappers=1:nokey=1",
		filePath,
	}
	output, timedOut, err := runCommandWithTimeout(60, "ffprobe", args, nil)
	if timedOut {
		return 0.0, errors.New("ffprobe timeout")
	}
	if err != nil {
		return 0.0, fmt.Errorf("ffprobe failed: %s", trimOutput(output))
	}
	value := strings.TrimSpace(output)
	seconds, parseErr := strconv.ParseFloat(value, 64)
	if parseErr != nil {
		return 0.0, parseErr
	}
	return seconds, nil
}

func listAudioDevices() ([]string, error) {
	if err := requireBinary("ffmpeg"); err != nil {
		return nil, err
	}
	args := []string{
		"-hide_banner",
		"-list_devices", "true",
		"-f", "dshow",
		"-i", "dummy",
	}
	output, _, err := runCommandWithTimeout(20, "ffmpeg", args, nil)
	if err != nil && output == "" {
		return nil, err
	}
	re := regexp.MustCompile(`"([^"]+)" \(audio\)`)
	matches := re.FindAllStringSubmatch(output, -1)
	devices := make([]string, 0)
	seen := make(map[string]bool)
	for i := 0; i < len(matches); i++ {
		name := strings.TrimSpace(matches[i][1])
		if name == "" || seen[name] {
			continue
		}
		seen[name] = true
		devices = append(devices, name)
	}
	return devices, nil
}

func buildState(opts transcribeOptions, textPath string, statePath string, text string, status string, checkpointOffset float64, chunkIndex int, chunkStart float64, chunkDuration float64, lastError string) transcriptionState {
	return transcriptionState{
		Version:                1,
		AudioPath:              opts.filePath,
		TextPath:               textPath,
		StatePath:              statePath,
		Status:                 status,
		UpdatedAt:              time.Now().Format(time.RFC3339),
		CheckpointOffset:       checkpointOffset,
		ChunkSeconds:           opts.chunkSeconds,
		ChunkIndex:             chunkIndex,
		ChunkStart:             chunkStart,
		ChunkDuration:          chunkDuration,
		Model:                  opts.model,
		Language:               opts.language,
		Temperature:            opts.temperature,
		BeamSize:               opts.beamSize,
		Translate:              opts.translate,
		TextLength:             len(text),
		LastError:              lastError,
		LastCompletedTimestamp: formatClock(checkpointOffset),
	}
}

func writeState(statePath string, state transcriptionState) error {
	data, err := json.MarshalIndent(state, "", "  ")
	if err != nil {
		return err
	}
	return ioutil.WriteFile(statePath, data, 0644)
}

func readState(statePath string) (transcriptionState, error) {
	var state transcriptionState
	data, err := ioutil.ReadFile(statePath)
	if err != nil {
		return state, err
	}
	if err := json.Unmarshal(data, &state); err != nil {
		return state, err
	}
	return state, nil
}

func readTextIfExists(path string) (string, error) {
	data, err := ioutil.ReadFile(path)
	if err != nil {
		return "", err
	}
	return string(data), nil
}

func runCommandWithTimeout(timeoutSeconds int, binary string, args []string, env []string) (string, bool, error) {
	cmd := exec.Command(binary, args...)
	if env != nil {
		cmd.Env = env
	}
	var buf bytes.Buffer
	cmd.Stdout = &buf
	cmd.Stderr = &buf

	if err := cmd.Start(); err != nil {
		return "", false, err
	}

	done := make(chan error, 1)
	go func() {
		done <- cmd.Wait()
	}()

	if timeoutSeconds <= 0 {
		err := <-done
		return buf.String(), false, err
	}

	select {
	case err := <-done:
		return buf.String(), false, err
	case <-time.After(time.Duration(timeoutSeconds) * time.Second):
		if cmd.Process != nil {
			_ = cmd.Process.Kill()
		}
		<-done
		return buf.String(), true, nil
	}
}

func requireBinary(name string) error {
	if _, err := exec.LookPath(name); err != nil {
		return fmt.Errorf("required binary not found in PATH: %s", name)
	}
	return nil
}

func requireFile(path string) (string, error) {
	path = strings.TrimSpace(path)
	if path == "" {
		return "", errors.New("file path is required")
	}
	absPath, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	info, err := os.Stat(absPath)
	if err != nil {
		return "", err
	}
	if info.IsDir() {
		return "", errors.New("path points to a directory, not a file")
	}
	return absPath, nil
}

func ensureDir(path string) error {
	if path == "" || path == "." {
		return nil
	}
	return os.MkdirAll(path, 0755)
}

func stripOuterQuotes(value string) string {
	trimmed := strings.TrimSpace(value)
	if len(trimmed) >= 2 {
		if (trimmed[0] == '"' && trimmed[len(trimmed)-1] == '"') || (trimmed[0] == '\'' && trimmed[len(trimmed)-1] == '\'') {
			return trimmed[1 : len(trimmed)-1]
		}
	}
	return trimmed
}

func replaceExt(path string, newExt string) string {
	base := strings.TrimSuffix(path, filepath.Ext(path))
	return base + newExt
}

func defaultRecordingPath(ext string) string {
	name := "recording_" + time.Now().Format("20060102_150405")
	if ext == "" {
		ext = ".wav"
	}
	return name + ext
}

func buildEncodeArgs(ext string, quality string) []string {
	switch ext {
	case ".mp3":
		if quality == "max" {
			return []string{"-codec:a", "libmp3lame", "-q:a", "0"}
		}
		bitrate := "192k"
		if quality == "low" {
			bitrate = "128k"
		} else if quality == "high" {
			bitrate = "320k"
		}
		return []string{"-codec:a", "libmp3lame", "-b:a", bitrate}
	case ".aac":
		bitrate := "160k"
		if quality == "low" {
			bitrate = "96k"
		} else if quality == "high" {
			bitrate = "256k"
		} else if quality == "max" {
			bitrate = "320k"
		}
		return []string{"-codec:a", "aac", "-b:a", bitrate}
	case ".ogg":
		level := "5"
		if quality == "low" {
			level = "3"
		} else if quality == "high" {
			level = "7"
		} else if quality == "max" {
			level = "9"
		}
		return []string{"-codec:a", "libvorbis", "-q:a", level}
	case ".flac":
		level := "5"
		if quality == "low" {
			level = "0"
		} else if quality == "high" {
			level = "8"
		} else if quality == "max" {
			level = "12"
		}
		return []string{"-codec:a", "flac", "-compression_level", level}
	default:
		return []string{"-c:a", "pcm_s16le"}
	}
}

func parseClock(raw string) (float64, error) {
	value := strings.TrimSpace(raw)
	if value == "" {
		return 0.0, nil
	}
	parts := strings.Split(value, ":")
	if len(parts) == 1 {
		return strconv.ParseFloat(parts[0], 64)
	}
	if len(parts) == 2 {
		minutes, err := strconv.Atoi(parts[0])
		if err != nil {
			return 0.0, err
		}
		seconds, err := strconv.ParseFloat(parts[1], 64)
		if err != nil {
			return 0.0, err
		}
		return float64(minutes)*60.0 + seconds, nil
	}
	if len(parts) == 3 {
		hours, err := strconv.Atoi(parts[0])
		if err != nil {
			return 0.0, err
		}
		minutes, err := strconv.Atoi(parts[1])
		if err != nil {
			return 0.0, err
		}
		seconds, err := strconv.ParseFloat(parts[2], 64)
		if err != nil {
			return 0.0, err
		}
		return float64(hours)*3600.0 + float64(minutes)*60.0 + seconds, nil
	}
	return 0.0, fmt.Errorf("invalid timestamp: %s", raw)
}

func parseChunkTimeoutSpec(raw string) (string, bool, bool, error) {
	value := strings.ToLower(strings.TrimSpace(raw))
	if value == "" || value == "auto" {
		return "auto", true, false, nil
	}
	if value == "0" || value == "none" || value == "off" || value == "no-limit" || value == "nolimit" || value == "unlimited" {
		return "none", false, true, nil
	}

	seconds, err := strconv.Atoi(value)
	if err != nil {
		return "", false, false, fmt.Errorf("invalid chunk timeout: %s", raw)
	}
	if seconds < 0 {
		return "", false, false, errors.New("chunk timeout must be >= 0")
	}
	if seconds == 0 {
		return "none", false, true, nil
	}
	return strconv.Itoa(seconds), false, false, nil
}

func resolveChunkTimeout(opts transcribeOptions) (int, string) {
	if opts.chunkTimeoutNone {
		return 0, "none"
	}
	if !opts.chunkTimeoutAuto {
		seconds, err := strconv.Atoi(strings.TrimSpace(opts.chunkTimeoutRaw))
		if err == nil && seconds > 0 {
			return seconds, fmt.Sprintf("%d sec (manual)", seconds)
		}
	}

	seconds := estimateAutoChunkTimeoutSec(opts.model, opts.chunkSeconds, opts.device)
	label := fmt.Sprintf("auto -> %d sec", seconds)
	if opts.model != "" {
		label += fmt.Sprintf(" (%s model", strings.TrimSpace(opts.model))
		if strings.TrimSpace(opts.device) != "" {
			label += ", " + strings.TrimSpace(opts.device)
		}
		label += ")"
	}
	return seconds, label
}

func estimateAutoChunkTimeoutSec(model string, chunkSeconds int, device string) int {
	if chunkSeconds <= 0 {
		chunkSeconds = 180
	}

	modelName := strings.ToLower(strings.TrimSpace(model))
	deviceName := strings.ToLower(strings.TrimSpace(device))

	factor := 16
	base := 600

	switch {
	case strings.Contains(modelName, "tiny"):
		factor = 4
		base = 180
	case strings.Contains(modelName, "base"):
		factor = 6
		base = 240
	case strings.Contains(modelName, "small"):
		factor = 9
		base = 300
	case strings.Contains(modelName, "medium"):
		factor = 14
		base = 420
	case strings.Contains(modelName, "turbo"):
		factor = 7
		base = 240
	case strings.Contains(modelName, "large"):
		factor = 22
		base = 720
	}

	if strings.Contains(deviceName, "cuda") || strings.Contains(deviceName, "gpu") {
		factor = int(math.Max(3, math.Floor(float64(factor)*0.45)))
		base = int(math.Max(120, math.Floor(float64(base)*0.5)))
	}

	timeout := base + chunkSeconds*factor
	if timeout < 300 {
		timeout = 300
	}
	if timeout > 21600 {
		timeout = 21600
	}
	return timeout
}

func formatClock(seconds float64) string {
	if seconds < 0 {
		seconds = 0
	}
	total := int(seconds)
	hours := total / 3600
	minutes := (total % 3600) / 60
	secs := total % 60
	if hours > 0 {
		return fmt.Sprintf("%02d:%02d:%02d", hours, minutes, secs)
	}
	return fmt.Sprintf("%02d:%02d", minutes, secs)
}

func formatSecondsForCLI(seconds float64) string {
	return fmt.Sprintf("%.3f", seconds)
}

func normalizeWhitespace(text string) string {
	return strings.Join(strings.Fields(strings.TrimSpace(text)), " ")
}

func trimOutput(output string) string {
	output = strings.TrimSpace(output)
	if output == "" {
		return "no details"
	}
	lines := strings.Split(output, "\n")
	if len(lines) <= 12 {
		return output
	}
	return strings.Join(lines[len(lines)-12:], "\n")
}

func cleanupTempDir(path string) {
	if path == "" {
		return
	}
	_ = os.RemoveAll(path)
}
