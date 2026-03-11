"""
Created by: Josue Hernandez
Last modified: 03-feb-2025

V1.2 Introduces pop window to select XY file to analyze
     Prevents chrashing when data is to nosy to perform peak deconvolution
v1.5 Fixes bug in peak deconvolution where FWHM was not being calculated correctly
v1.6 Tries to fine tune sensitivity for peak detection when data is too noise (i.e more than 7 peks detected)
v1.7 Improves peak detection by removing peak with unreasonable FWHM (i.e more than 0.5)
v1.8 Incorporates R2 into determining the best fit for the peak deconvolution & improves multiselect menu for references
v1.9 Modifies code so it can run as .exe given the folder structure is followed
v2.0 Modifies functions so that X and Y columns must be specified for the XY_data df
v2.1 Adds a pop up window to ask the user if they are appy with the detected peaks
v2.2 Aims to introduce the baseline offset during peak deconvolution
v2.3 Lets the user input the number of windows and the sensitivity for each window
v2.4 Improves the ploting with references mini
v2.5 Adds menu to let user define the 2theta range for the analysis and fixes error when plotting with NO references

"""

# %%
import os
import pandas as pd
import numpy as np
import seaborn as sns
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from pathlib import Path
from datetime import datetime

from pybaselines import Baseline
from scipy.signal import find_peaks, peak_widths, savgol_filter
from scipy.optimize import curve_fit
import scipy.optimize as opt  # To fit peaks to gaussian


import tkinter as tk  # To create pop up menus
from tkinter import ttk
from tkinter import messagebox  # To create pop up messages

from mpl_interactions import ioff, panhandler, zoom_factory  # to zoom in

from scipy.ndimage import uniform_filter1d
# Force consistent backend
# import matplotlib
# matplotlib.use('Agg')  # Use the 'Agg' backend when running on a server (THIS ENSURE ALL PLOTS LOOK AS IN THE INTERACTIVE WINDOW)


# %% FUNCTION DEFINITION
def menu(message, options):
    class MenuDialog:
        def __init__(self, root, message, options):
            self.choice = None
            self.window = tk.Toplevel(root)
            self.window.title("Select an Option")

            tk.Label(self.window, text=message).pack(pady=10)

            for i, option in enumerate(options):
                button = tk.Button(
                    self.window, text=option, command=lambda i=i: self.select_option(i)
                )
                button.pack(pady=5)

            self.window.protocol("WM_DELETE_WINDOW", self.on_closing)

        def select_option(self, i):
            self.choice = i + 1
            self.window.destroy()

        def on_closing(self):
            self.choice = None
            self.window.destroy()

    root = tk.Tk()
    root.withdraw()  # Hide the main window

    dialog = MenuDialog(root, message, options)
    root.wait_window(dialog.window)  # Wait until the window is closed

    root.destroy()  # Destroy the main window
    return dialog.choice


def select_file():
    import tkinter as tk
    from tkinter import filedialog
    import os

    root = tk.Tk()
    root.withdraw()  # Hide the root window
    file_path = filedialog.askopenfilename(title="Select Experimental Measurement File")

    if file_path:
        file_name = os.path.basename(file_path)
        creation_date = os.path.getctime(file_path)
        directory = file_path  # Include the file name as part of the directory
        file_info = {
            "File Name": f"{file_name}",
            "Creation Date": pd.to_datetime(creation_date, unit="s"),
            "Directory": directory,
        }

        print(
            f"Selected file: {file_info['File Name']}, Creation Date: {file_info['Creation Date']}, Directory: {file_info['Directory']}"
        )
        return file_info
    else:
        print("No file selected.")
        return None


def read_references(file_name):
    """
    Reads a CSV file from the raw_data folder directory.
    """

    current_dir = os.getcwd()
    # Navigate to the reference data folder (one level up and into 'data/raw')
    file_path = os.path.join(current_dir, "reference_patterns", file_name)
    file_path = os.path.normpath(file_path)  # Normalize the path for compatibility

    # Load all sheets into a dictionary of DataFrames
    df = pd.read_excel(file_path, sheet_name=None, header=None)  # Read all sheets
    return df


def predict_kalpha2_peak(twotheta1, lambda1=1.5406, lambda2=1.5444):
    theta1 = np.radians(twotheta1 / 2)  # Convert to radians
    theta2 = np.arcsin((lambda2 / lambda1) * np.sin(theta1))  # Apply Bragg's law
    return np.degrees(2 * theta2)  # Convert back to degrees


def window_maker(XY_data, peak_position, window=2, x_column="X", y_column="Y"):
    mask = (XY_data[x_column] >= peak_position - window / 2) & (
        XY_data[x_column] <= peak_position + window / 2
    )
    x_data = XY_data[x_column][mask]
    y_data = XY_data[y_column][mask]
    result_df = pd.DataFrame({x_column: x_data, y_column: y_data})
    return result_df


def adaptive_peak_detection(local_data, sensitivity=1.0, x_column="X", y_column="Y"):
    """
    Dynamically adjusts peak detection parameters based on local intensity variations.

    Parameters:
    - local_data: DataFrame with 'X' and 'Y' coluumns (intensity).
    - sensitivity: Factor to scale prominence (higher = fewer peaks, lower = more peaks).

    Returns:
    - Peak positions and intensities as a DataFrame.
    """
    y = local_data[y_column].values

    # Adaptive prominence: 10% of peak height variation
    prominence = sensitivity * (np.max(y) - np.min(y)) * 0.1
    height = np.max(y) * 0.015  # 10% of max intensity

    # Find peaks with adaptive parameters
    peaks, properties = find_peaks(y, prominence=prominence, height=height)

    peak_positions = local_data.iloc[peaks][x_column].values
    peak_intensities = local_data.iloc[peaks][y_column].values

    return pd.DataFrame(
        {"Peak_Position": peak_positions, "Peak_Intensity": peak_intensities}
    )


def ask_user_for_2theta_range():
    global two_theta_lower_bound, two_theta_upper_bound  # Only use globals for 2θ range

    # Create the root window
    root = tk.Tk()
    root.withdraw()  # Hide the main window

    # Create a top-level pop-up window
    top = tk.Toplevel(root)
    top.title("2θ Range Input")
    top.geometry("300x250")

    # Label and input for 2θ range
    range_label = tk.Label(top, text="Enter 2θ range (in degrees):")
    range_label.pack(pady=10)

    lower_entry = tk.Entry(top)
    lower_entry.insert(0, "10")  # Default lower bound
    lower_entry.pack(pady=5)

    upper_entry = tk.Entry(top)
    upper_entry.insert(0, "90")  # Default upper bound
    upper_entry.pack(pady=5)

    def on_submit():
        global two_theta_lower_bound, two_theta_upper_bound

        # Get values
        two_theta_lower_bound = int(lower_entry.get())
        two_theta_upper_bound = int(upper_entry.get())

        print(f"2θ lower bound: {two_theta_lower_bound}°")
        print(f"2θ upper bound: {two_theta_upper_bound}°")

        # Close window
        top.quit()
        top.destroy()

    # Submit button
    submit_button = tk.Button(top, text="Submit", command=on_submit)
    submit_button.pack(pady=20)

    # Wait for user input
    top.mainloop()

    return two_theta_lower_bound, two_theta_upper_bound


def format_chemical_formula(formulas):
    import re

    """
    Converts a chemical formula or list of formulas into LaTeX strings for matplotlib.
    
    Example: "CsSnBr3" → r'$CsSnBr_3$'
    """

    def format_one(formula):
        # Insert underscores before numbers (e.g., Br3 → Br_3)
        formatted = re.sub(r"(\D)(\d+)", r"\1_\2", formula)
        return rf"$\mathrm{{{formatted}}}$"  # Use upright font in math mode

    if isinstance(formulas, str):
        return format_one(formulas)
    elif isinstance(formulas, list):
        return [format_one(f) for f in formulas]
    else:
        raise TypeError("Input must be a string or a list of strings.")


# %% CHECKS IN WHAT TYPE OF ENVIRONMET THE CODE IS RUNNING


def is_running_in_vscode_interactive():
    try:
        from IPython import (
            get_ipython,
        )  # Import inside the function to avoid Pylance errors

        return "IPKernelApp" in get_ipython().config
    except (NameError, ImportError, AttributeError):
        return False


if is_running_in_vscode_interactive():
    print("Running in VS Code Interactive Window")
else:
    print("Running in Terminal")
    # Force consistent backend for saving figures
    # import matplotlib
    # matplotlib.use('Agg')  # Use the 'Agg' backend when running on a server (THIS ENSURE ALL PLOTS LOOK AS IN THE INTERACTIVE WINDOW)

# %% Load the Excel file
current_dir = os.getcwd()
file_name = "reference_patterns.xlsx"

# Load all sheets into a dictionary of DataFrames
dfs = read_references(file_name)

# Process each sheet
df_dict = {}  # Dictionary to store processed DataFrames
for sheet_name, df in dfs.items():
    df.columns = df.iloc[0]  # Set the first row as column names
    df = df[1:].reset_index(drop=True)  # Drop the first row and reset the index
    df = df.drop("No.", axis=1)
    df_dict[f"{sheet_name}"] = df  # Store in dictionary with dynamic names

num_sheets = len(df_dict)


# %% Ploting reference patterns
figsizeXRD = (7, 5)  # Width, Height in inches
###
colors = sns.color_palette("magma", num_sheets)

# Iterate over each DataFrame in df_dict and plot separately
for i, (sheet_name, df) in enumerate(df_dict.items()):
    try:
        x = df["2Theta[deg]"].astype(float)  # Convert to float if needed
        y = df["I [%]"].astype(float)
        hkl = df[["h", "k", "l"]]  # Assuming h, k, l columns exist in the DataFrame

        # Create a new figure for each compound
        fig = plt.figure(figsize=figsizeXRD, dpi=300)
        plt.vlines(x, ymin=0, ymax=y, color=colors[i], alpha=0.7)

        # Formatting
        plt.xlabel(r"2$\theta$ (deg)")
        plt.ylabel("Intensity [%]")
        plt.title(f"XRD Reference Pattern - {sheet_name}")

        # Set axis limits
        plt.xlim(5, 100)
        plt.ylim(0, 120)

        # Major and minor ticks
        plt.xticks(range(10, 101, 10))  # Major ticks every 10 degrees
        plt.minorticks_on()
        plt.gca().xaxis.set_minor_locator(
            plt.MultipleLocator(5)
        )  # Minor ticks every 5 degrees
        plt.grid(True, which="both", linestyle=":", linewidth=0.2)

        # Annotate peaks with intensity > 15%
        for idx, intensity in enumerate(y):
            if intensity > 15:  # If the intensity is higher than 15%
                # Get the corresponding Miller indices for this peak
                miller_indices = hkl.iloc[idx]
                # Annotate at the top of the peak with no commas and rotated 90 degrees
                plt.annotate(
                    f"({miller_indices['h']}{miller_indices['k']}{miller_indices['l']})",
                    (x[idx], y[idx]),
                    textcoords="offset points",
                    xytext=(0, 10),  # Offset the annotation slightly
                    ha="center",
                    fontsize=8,
                    rotation=90,
                )

        save_dir = os.path.join(
            "plots", "reference_plots"
        )  # Define the relative path from 'scripts' to 'plots/xrd_plots'
        os.makedirs(save_dir, exist_ok=True)  # Create the directory if it doesn't exist

        # Save the figure in the correct folder
        fig.set_size_inches(7, 5)
        fig.savefig(
            os.path.join(save_dir, f"reference pattern of {sheet_name}.png"),
            bbox_inches="tight",
        )
        plt.close(fig)

    except KeyError:
        print(f"Skipping {sheet_name} - Required columns not found.")

reference_patterns = list(df_dict.keys())
# %%
print(">> PROGRAM STARTED")
print("\n\n\nXRD Reference patterns available:")
print(reference_patterns)

# %%
# Example usage
xy_file_info = select_file()
xy_file_name = xy_file_info["File Name"]
xy_file_path = xy_file_info["Directory"]
XY_data = pd.read_csv(xy_file_path, sep=r"\s+", header=None, names=["X", "Y"])

# Construct session output directory using sample name + timestamp
session_id = f"{Path(xy_file_path).stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
output_dir = Path("plots") / session_id

two_theta_L, two_theta_U = ask_user_for_2theta_range()
# %%


def detect_and_subtract_background(
    XY_data, two_theta_L, two_theta_U, save_dir="plots", window=55, percentile=5
):
    """
    Detects and subtracts background from XY data.

    Parameters:
    - XY_data: DataFrame with columns 'X' and 'Y'
    - window: Window size for rolling background detection (larger for smoother background)
    - percentile: Percentile to estimate background (low percentile captures baseline noise)

    Returns:
    - XY_data_corrected: DataFrame with columns 'X', 'Y', and 'Y_Corrected'
    """

    X = XY_data["X"]
    Y = XY_data["Y"]

    # Background estimation using a rolling low percentile filter (or rolling min)
    def rolling_percentile(data, window, percentile):
        rolling_bg = []
        for i in range(len(data)):
            start = max(0, i - window // 2)
            end = min(len(data), i + window // 2)
            rolling_bg.append(np.percentile(data[start:end], percentile))
        return np.array(rolling_bg)

    background = rolling_percentile(Y, window, percentile)
    Y_corrected = Y - background

    # Plotting
    fig1 = plt.figure(figsize=figsizeXRD, dpi=300)
    plt.plot(X, Y, label="Original Data", color="#003a6b", linewidth=0.5)
    plt.plot(
        X, background, label="Detected Background", color="#fc5000", linewidth=0.85
    )

    # Formatting

    plt.xlabel(r"2$\theta$ (deg)")
    plt.ylabel("Intensity")
    plt.title(f"Experimental XRD data and background)")
    plt.legend(loc="upper right", fontsize="small")

    plt.xlim(two_theta_L, two_theta_U)
    # Set x-axis ticks (with minor ticks)
    plt.xticks(range(two_theta_L, two_theta_U + 1, 10))
    plt.minorticks_on()
    plt.gca().xaxis.set_minor_locator(plt.MultipleLocator(1))
    plt.grid(True, which="both", linestyle=":", linewidth=0.2)
    plt.show()

    # Return a new DataFrame with corrected data
    XY_data_corrected = XY_data.copy()
    XY_data_corrected["Y_Corrected"] = Y_corrected
    fig2 = plt.figure(figsize=figsizeXRD, dpi=300)
    plt.plot(
        X,
        XY_data_corrected["Y_Corrected"],
        label="Data without background",
        color="gray",
        linewidth=0.5,
    )
    plt.xlabel(r"2$\theta$ (deg)")
    plt.ylabel("Intensity")
    plt.title(f"Experimental XRD data without background)")
    plt.legend(loc="upper right", fontsize="small")

    plt.xlim(two_theta_L, two_theta_U)
    # Set x-axis ticks (with minor ticks)
    plt.xticks(range(two_theta_L, two_theta_L + 1, 10))
    plt.minorticks_on()
    plt.gca().xaxis.set_minor_locator(plt.MultipleLocator(1))
    plt.grid(True, which="both", linestyle=":", linewidth=0.2)
    plt.show()

    xrd_save_dir = os.path.join(save_dir, "XRD_plots")
    os.makedirs(xrd_save_dir, exist_ok=True)

    # Save the figure in the correct folder
    fig1.set_size_inches(7, 5)
    fig2.set_size_inches(7, 5)
    fig1.savefig(
        os.path.join(xrd_save_dir, "background_identification.png"), bbox_inches="tight"
    )
    fig2.savefig(os.path.join(xrd_save_dir, "background_removed.png"), bbox_inches="tight")
    plt.close(fig1)
    plt.close(fig2)

    return XY_data_corrected


def ask_user_remove_background():
    """Pop-up menu to ask the user if they want to remove the background."""
    import tkinter as tk  # To create pop up menus
    from tkinter import ttk
    from tkinter import messagebox  # To create pop up messages

    # Create a standalone Tk root instance
    root = tk.Tk()
    root.withdraw()  # Hide the root window (makes it less intrusive)

    # Display the Yes/No messagebox
    response = messagebox.askyesno(
        "Background Removal", "Do you want to remove the background?"
    )

    # Properly destroy the hidden root window
    root.destroy()

    return response


XY_data = detect_and_subtract_background(
    XY_data, two_theta_L, two_theta_U, save_dir=str(output_dir), window=100, percentile=2.5
)
remove_background = ask_user_remove_background()
# %%
if remove_background:
    XY_data["Y"] = XY_data["Y_Corrected"]
    XY_data = XY_data.drop(columns=["Y_Corrected"])
    print("Background has been removed.")
else:
    print("Background removal skipped. Using original Y data.")

# %%
# Normalize Y values to range between 0 and 100
XY_data["Normalized Intensity"] = (
    100
    * (XY_data["Y"] - XY_data["Y"].min())
    / (XY_data["Y"].max() - XY_data["Y"].min())
)
#
smoothed_y = savgol_filter(
    XY_data["Normalized Intensity"], window_length=15, polyorder=4
)  # Adjust window_length and polyorder as needed


# %%
def detect_all_peaks(XY_data, sensitivities, n_windows=1, x_column="X", y_column="Y"):
    """
    Detects peaks using adaptive peak detection across dynamically generated overlapping windows.

    Parameters:
    - XY_data: DataFrame with 'X' and 'Y' (intensity).
    - sensitivity: Sensitivity factor for adaptive peak detection.
    - n_windows: Number of overlapping windows to divide the data.

    Returns:
    - DataFrame with unique peak positions and intensities.
    """
    x_min, x_max = XY_data[x_column].min(), XY_data[x_column].max()
    window_size = (x_max - x_min) / n_windows
    overlap = window_size * 0.12  # 25% overlap

    windows = [
        (x_min + i * (window_size - overlap), x_min + (i + 1) * window_size)
        for i in range(n_windows)
    ]

    peak_data_list = []
    adjusted_sensitivity = sensitivities[0]

    for i, (start, end) in enumerate(windows):
        adjusted_sensitivity = sensitivities[i]
        print(f"Sensitivity of window {i}: {adjusted_sensitivity}")
        window_data = XY_data[(XY_data[x_column] >= start) & (XY_data[x_column] <= end)]
        peaks = adaptive_peak_detection(
            window_data,
            sensitivity=adjusted_sensitivity,
            x_column=x_column,
            y_column=y_column,
        )
        peak_data_list.append(peaks)

    # Merge results and remove duplicates
    all_peaks = pd.concat(peak_data_list).drop_duplicates().reset_index(drop=True)
    return all_peaks, windows


def plot_XY_data_w_peak_detection(
    XY_data, peak_data, windows, two_theta_L, two_theta_U, save_dir="plots", x_column="X", y_column="Y"
):
    """Plots XY data with detected peaks, respecting existing design choices."""
    fig = plt.figure(figsize=figsizeXRD, dpi=300)
    plt.scatter(
        XY_data[x_column], XY_data[y_column], color="black", s=0.5, label="Data"
    )
    plt.scatter(
        peak_data["Peak_Position"],
        peak_data["Peak_Intensity"],
        color="red",
        s=5,
        label="Detected Peaks",
    )

    smoothed_y = savgol_filter(XY_data[y_column], window_length=11, polyorder=4)
    plt.plot(
        XY_data[x_column],
        smoothed_y,
        color="#1f77b4",
        linewidth=0.4,
        label="Smoothed data",
    )

    # Plot vertical lines to show window regions
    for start, end in windows:
        plt.axvline(x=start, color="gray", linestyle="--", linewidth=0.8)
        plt.axvline(x=end, color="gray", linestyle="--", linewidth=0.8)

    plt.xlabel(r"2$\theta$ (deg)")
    plt.ylabel(y_column)
    plt.title(f"Experimental XRD data with peak detection")
    plt.legend(loc="upper right", fontsize="small")
    plt.xlim(XY_data[x_column].min(), XY_data[x_column].max())

    plt.xlim(two_theta_L, two_theta_U)
    # Set x-axis ticks (with minor ticks)
    plt.xticks(range(two_theta_L, two_theta_U + 1, 10))
    plt.minorticks_on()
    plt.gca().xaxis.set_minor_locator(plt.MultipleLocator(1))
    plt.grid(True, which="both", linestyle=":", linewidth=0.2)

    plt.show()

    xrd_save_dir = os.path.join(save_dir, "XRD_plots")
    os.makedirs(xrd_save_dir, exist_ok=True)

    # Save the figure in the correct folder
    fig.set_size_inches(7, 5)
    fig.savefig(
        os.path.join(xrd_save_dir, f"XRD with peak detection.png"), bbox_inches="tight"
    )
    plt.close(fig)


# %%
def ask_user_sensitivities():
    """
    Asks the user for the number of windows and then asks for the sensitivity values
    for each window.

    Returns:
        n_windows (int): The selected number of windows.
        sensitivities (list of float): The entered sensitivity values.
    """
    # Ask for the number of windows
    while True:
        try:
            n_windows = int(input("Enter the number of windows: "))
            if n_windows < 1:
                raise ValueError("The number of windows must be at least 1.")
            break
        except ValueError as e:
            print(f"Invalid input: {e}. Please enter a valid number of windows.")

    # Ask for sensitivity values for each window
    sensitivities = []
    for i in range(n_windows):
        while True:
            try:
                sensitivity = float(input(f"Enter sensitivity for window {i + 1}: "))
                sensitivities.append(sensitivity)
                break
            except ValueError:
                print("Invalid input. Please enter a valid number for sensitivity.")

    return n_windows, sensitivities


# %%


def ask_peak_confirmation():
    """Ask the user if they are happy with the detected peaks and return True (Yes) or False (No)."""

    root = tk.Toplevel()  # Use Toplevel() for a clean new window
    root.withdraw()
    root.grab_set()
    response = messagebox.askyesno(
        "Peak Confirmation", "Are you happy with the detected peaks?"
    )

    root.destroy()  # Ensure the root window is destroyed
    return response


# %%
is_happy = False

while is_happy is False:
    n_windows, sensitivities = ask_user_sensitivities()
    print(f"Selected number of windows: {n_windows}")
    print(f"Sensitivity values: {sensitivities}")
    # Detect peaks and plot
    peak_data, windows = detect_all_peaks(
        XY_data,
        sensitivities,
        n_windows=n_windows,
        x_column="X",
        y_column="Normalized Intensity",
    )
    plot_XY_data_w_peak_detection(
        XY_data,
        peak_data,
        windows,
        two_theta_L,
        two_theta_U,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )

    # Example usage
    is_happy = ask_peak_confirmation()


print(f"User is happy with fit: {is_happy}")
print("Peak data:")
print(peak_data)


# %%


def multi_select_menu(message, options):
    """
    Improved version: Allows user to select between:
      a) Plot data without any reference patterns
      b) Plot data with one or more reference patterns

    Returns:
    - List of selected reference patterns (empty if "Plot without reference patterns" is chosen).
    - Boolean flag indicating whether to plot with reference patterns.
    """

    selected_refs = []

    root = tk.Toplevel()
    root.title("Select Reference Patterns")

    tk.Label(root, text=message).pack(pady=10)

    selection_mode = tk.StringVar(value="no_refs")

    # Radio buttons to choose whether to plot with or without reference patterns
    tk.Radiobutton(
        root,
        text="Plot without reference patterns",
        variable=selection_mode,
        value="no_refs",
    ).pack(anchor="w", padx=10)
    tk.Radiobutton(
        root,
        text="Plot with selected reference patterns",
        variable=selection_mode,
        value="with_refs",
    ).pack(anchor="w", padx=10)

    vars_list = []  # list of (option, tk.IntVar) pairs for checkboxes

    # Frame to hold checkboxes (for better spacing)
    checkbox_frame = tk.Frame(root)
    checkbox_frame.pack(pady=10)

    # Create a checkbox for each option (initially disabled)
    for option in options:
        var = tk.IntVar()
        chk = tk.Checkbutton(
            checkbox_frame, text=option, variable=var, state=tk.DISABLED
        )
        chk.pack(anchor="w")
        vars_list.append((option, var))

    # Function to toggle checkbox states
    def update_checkbox_state():
        new_state = tk.NORMAL if selection_mode.get() == "with_refs" else tk.DISABLED
        for _, var in vars_list:
            var.set(0)  # clear any existing selections
        for chk in checkbox_frame.winfo_children():
            chk.config(state=new_state)

    selection_mode.trace_add("write", lambda *args: update_checkbox_state())

    # When the user clicks "Submit"
    def on_submit():
        nonlocal selected_refs
        if selection_mode.get() == "with_refs":
            selected_refs = [option for option, var in vars_list if var.get() == 1]
        root.destroy()

    submit_button = tk.Button(root, text="Submit", command=on_submit)
    submit_button.pack(pady=10)

    root.grab_set()  # Makes window modal
    root.wait_window()

    return selected_refs


# %%


def plot_XY_data_with_selected_references_OG(
    XY_data,
    df_dict,
    selected_refs,
    peak_data,
    two_theta_L,
    two_theta_U,
    save_dir="plots",
    x_column="X",
    y_column="Y",
):
    """
    Plots experimental XRD data and overlays multiple reference patterns (if selected).

    Handles case where no reference patterns are selected.
    """

    fig, ax = plt.subplots(figsize=figsizeXRD, dpi=300)  # Correctly get figure and axis

    sample_color = "#05487a"  # Color for experimental data

    # Plot experimental data
    ax.plot(
        XY_data[x_column],
        XY_data[y_column],
        color=sample_color,
        linewidth=0.5,
        label="Experimental Data",
    )

    # Plot detected peaks
    ax.vlines(
        peak_data["Peak_Position"],
        ymin=-5,
        ymax=-10,
        color=sample_color,
        linewidth=1,
        alpha=0.8,
    )
    ax.text(
        two_theta_U + 1,
        -8,
        "Sample",
        fontsize=8,
        color=sample_color,
        ha="left",
        va="center",
    )

    # Handle the case where no reference patterns were selected
    # Handle the case where no reference patterns were selected
    if not selected_refs:
        # Set plot limits and labels
        ax.set_xlabel(r"2$\theta$ (deg)")
        ax.set_ylabel(y_column)
        ax.set_title("Experimental XRD Data (No Reference Patterns)")
        ax.set_xlim(two_theta_L, two_theta_U + 10)

        exp_max = XY_data[y_column].max()
        ax.set_ylim(-15, exp_max + 10)

        ax.axhline(y=0, color="black", linestyle="-", linewidth=0.8)

        ax.set_xticks(range(two_theta_L, two_theta_U + 1, 10))
        ax.xaxis.set_minor_locator(plt.MultipleLocator(2))
        plt.show()

        # Save plot
        xrd_save_dir = os.path.join(save_dir, "XRD_plots")
        os.makedirs(xrd_save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(xrd_save_dir, "XRD data - no references - style 1.png"),
            bbox_inches="tight",
        )
        plt.close(fig)
        return

    # Reference pattern plotting (only if references are selected)
    n_ref = len(selected_refs)
    ref_colors = sns.color_palette("magma", n_colors=n_ref)

    band_height = 5
    start_band_top = -15
    spacing = 5

    # Plot each reference pattern in its own band.
    for i, (ref, ref_label) in enumerate(zip(selected_refs, selected_refs_labels)):
        if ref in df_dict:
            ref_df = df_dict[ref]
            print(f"Crystallographic data for reference pattern '{ref}':")
            print(ref_df)

            x_ref = ref_df["2Theta[deg]"].astype(float)
            y_ref = ref_df["I [%]"].astype(float)
            color = ref_colors[i]

            spacing = 5
            band_top = start_band_top - i * band_height - i * spacing
            band_bottom = band_top - band_height

            ax.vlines(
                x_ref,
                ymin=band_bottom,
                ymax=band_top,
                color=color,
                alpha=0.7,
                linewidth=1,
            )
            ax.text(
                two_theta_U + 1,
                (band_top + band_bottom) / 2,
                ref_label,
                fontsize=8,
                color=color,
                ha="left",
                va="center",
            )
        else:
            print(f"Warning: Reference pattern '{ref}' not found in df_dict.")

    # Axis & layout

    ax.set_xlabel(r"2$\theta$ (deg)")
    ax.set_ylabel(f"{y_column} (a.u.)")
    ax.set_title("Experimental XRD Data with Reference Patterns")
    ax.set_xlim(two_theta_L, two_theta_U + 10)
    # Remove top and bottom spines
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    exp_max = XY_data[y_column].max()
    y_upper = exp_max + 10

    last_band_bottom = start_band_top - n_ref * band_height - n_ref * spacing
    y_lower = last_band_bottom - 5
    ax.set_ylim(y_lower, y_upper)

    ax.axhline(y=0, color="black", linestyle="-", linewidth=0.8)

    def y_tick_formatter(y, pos):
        return f"{y:.0f}" if y >= 0 else ""

    ax.yaxis.set_major_formatter(mticker.FuncFormatter(y_tick_formatter))

    def filter_ticks(ticks):
        return [tick for tick in ticks if tick >= 0]

    ax.yaxis.set_major_locator(mticker.FixedLocator(filter_ticks(ax.get_yticks())))
    ax.set_xticks(range(two_theta_L, two_theta_U, 10))
    ax.xaxis.set_minor_locator(plt.MultipleLocator(2))

    plt.show()
    xrd_save_dir = os.path.join(save_dir, "XRD_plots")
    os.makedirs(xrd_save_dir, exist_ok=True)

    # Save the figure in the correct folder
    fig.set_size_inches(7, 5)
    fig.savefig(os.path.join(xrd_save_dir, f"XRD data-style 1.png"), bbox_inches="tight")
    plt.close(fig)


# %%
def plot_XY_data_with_selected_references(
    XY_data,
    df_dict,
    selected_refs,
    peak_data,
    two_theta_L,
    two_theta_U,
    save_dir="plots",
    x_column="X",
    y_column="Y",
):
    """
    Plots experimental XRD data and overlays multiple reference patterns as well as
    detected experimental peaks.

    Parameters:
      - XY_data: DataFrame with columns 'X' (2Theta) and 'Y_normalized' (Intensity)
      - df_dict: Dictionary where keys are reference pattern names and values are DataFrames
                 with a column "2Theta[deg]" and "I [%]" (Intensity)
      - selected_refs: List of reference pattern names (strings) selected by the user.
      - peak_data: DataFrame with detected peaks (must contain '2Theta' and 'Intensity')

    Returns:
    - DataFrame with ['2Theta', 'Intensity', 'FWHM', 'CODR2', 'Height', 'Sigma']
    """

    fig = plt.figure(figsize=figsizeXRD, dpi=300)

    sample_color = "#05487a"  # Define color for experimental data
    # Plot the experimental XRD data (usually a curve in the positive y region)
    plt.plot(
        XY_data[x_column],
        XY_data[y_column],
        color=sample_color,
        linewidth=0.5,
        label="Experimental Data",
    )

    # Plot the experimental peak positions.
    plt.vlines(
        peak_data["Peak_Position"],
        ymin=-5,
        ymax=-10,
        color=sample_color,
        linewidth=1,
        alpha=0.8,
    )
    plt.text(
        two_theta_U + 1,
        -8,
        "Sample",
        fontsize=8,
        color=sample_color,
        ha="left",
        va="center",
    )

    n_ref = len(selected_refs)  # Determine the number of selected reference patterns
    ref_colors = sns.color_palette(
        "magma", n_colors=n_ref
    )  # Get unique colors for each reference using the "magma" colormap.

    band_height = (
        5  # Define a fixed band height for each reference pattern (vertical span in y)
    )
    start_band_top = -15  # for the first (topmost) reference pattern

    # Plot each reference pattern in its own band.
    for i, (ref, ref_label) in enumerate(zip(selected_refs, selected_refs_labels)):
        if ref in df_dict:
            ref_df = df_dict[ref]

            x_ref = ref_df["2Theta[deg]"].astype(float)
            y_ref = ref_df["I [%]"].astype(float)
            color = ref_colors[i]

            spacing = 5
            band_top = start_band_top - i * band_height - i * spacing
            band_bottom = band_top - band_height

            plt.vlines(
                x_ref,
                ymin=band_bottom,
                ymax=band_top,
                color=color,
                alpha=0.7,
                linewidth=1,
            )
            plt.text(
                two_theta_U + 1,
                (band_top + band_bottom) / 2,
                ref_label,
                fontsize=8,
                color=color,
                ha="left",
                va="center",
            )
        else:
            print(f"Warning: Reference pattern '{ref}' not found in df_dict.")

    # If only one reference is selected, plot its peaks as dotted vertical lines with intensities
    if len(selected_refs) == 1 and selected_refs[0] in df_dict:
        single_ref_df = df_dict[selected_refs[0]]
        x_ref_single = single_ref_df["2Theta[deg]"].astype(float)
        y_ref_single = single_ref_df["I [%]"].astype(float)
        max_intensity = XY_data[y_column].max()
        scaled_intensity = (y_ref_single / y_ref_single.max()) * max_intensity
        plt.vlines(
            x_ref_single,
            ymin=0,
            ymax=scaled_intensity,
            color="gray",
            linestyle="-",
            linewidth=0.8,
            alpha=0.6,
        )

    # Formatting and axis adjustments:
    plt.xlabel(r"2$\theta$ (deg)")
    plt.ylabel(f"{y_column} (a.u.)")
    plt.title("Experimental XRD Data with Reference Patterns")
    plt.xlim(two_theta_L - 5, two_theta_U + 10)

    exp_max = XY_data[y_column].max()
    y_upper = exp_max + 10
    if n_ref > 0:
        last_band_bottom = start_band_top - n_ref * band_height - n_ref * spacing
        y_lower = last_band_bottom - 5
    else:
        y_lower = -15

    plt.ylim(y_lower, y_upper)

    plt.axhline(y=0, color="black", linestyle="-", linewidth=0.8)

    def y_tick_formatter(y, pos):
        return f"{y:.0f}" if y >= 0 else ""

    plt.gca().yaxis.set_major_formatter(mticker.FuncFormatter(y_tick_formatter))

    def filter_ticks(ticks):
        return [tick for tick in ticks if tick >= 0]

    plt.gca().yaxis.set_major_locator(
        mticker.FixedLocator(filter_ticks(plt.gca().get_yticks()))
    )

    plt.xticks(range(two_theta_L, two_theta_U + 1, 10))
    plt.minorticks_on()
    plt.gca().xaxis.set_minor_locator(plt.MultipleLocator(2))

    plt.show()
    xrd_save_dir = os.path.join(save_dir, "XRD_plots")
    os.makedirs(xrd_save_dir, exist_ok=True)

    # Save the figure in the correct folder
    fig.set_size_inches(7, 5)
    fig.savefig(os.path.join(xrd_save_dir, f"XRD data-style 2.png"), bbox_inches="tight")
    plt.close(fig)


# %%
def plot_XY_data_with_selected_references_mini(
    XY_data,
    df_dict,
    selected_refs,
    peak_data,
    two_theta_L,
    two_theta_U,
    save_dir="plots",
    x_column="X",
    y_column="Y",
):
    """
    Plots experimental XRD data and overlays multiple reference patterns as well as
    detected experimental peaks.
    """
    fig, ax = plt.subplots(figsize=figsizeXRD, dpi=300)  # Correctly get figure and axis

    sample_color = "#05487a"
    ax.plot(
        XY_data[x_column],
        XY_data[y_column],
        color=sample_color,
        linewidth=0.5,
        label="Experimental Data",
    )

    ax.vlines(
        peak_data["Peak_Position"],
        ymin=-5,
        ymax=-10,
        color=sample_color,
        linewidth=1,
        alpha=0.8,
    )

    ax.text(
        two_theta_U + 1,
        -8,
        "Sample",
        fontsize=8,
        color=sample_color,
        ha="left",
        va="center",
    )

    if not selected_refs:
        ax.set_xlabel(r"2$\theta$ (deg)")
        ax.set_ylabel(y_column)
        ax.set_title("Experimental XRD Data (No Reference Patterns)")

        ax.set_xlim(5, 100)
        exp_max = XY_data[y_column].max()
        ax.set_ylim(-15, exp_max + 10)

        ax.axhline(y=0, color="black", linestyle="-", linewidth=0.8)
        ax.set_xticks(range(two_theta_L, two_theta_U + 1, 10))
        ax.xaxis.set_minor_locator(plt.MultipleLocator(2))

        plt.show()
        return

    n_ref = len(selected_refs)
    ref_colors = sns.color_palette("magma", n_colors=n_ref)

    band_height = 12
    start_band_top = -15

    for i, (ref, ref_label) in enumerate(zip(selected_refs, selected_refs_labels)):
        if ref in df_dict:
            ref_df = df_dict[ref]
            x_ref = ref_df["2Theta[deg]"].astype(float)
            y_ref = ref_df["I [%]"].astype(float)
            y_ref = (y_ref / y_ref.max()) * band_height  # Normalize intensity
            color = ref_colors[i]

            spacing = 2.5
            band_top = start_band_top - i * (band_height + spacing)
            band_bottom = band_top - band_height

            ax.vlines(
                x_ref,
                ymin=band_bottom,
                ymax=band_bottom + y_ref,
                color=color,
                linewidth=0.75,
            )
            ax.hlines(
                band_bottom, xmin=0, xmax=two_theta_U, color=color, linewidth=0.12
            )
            ax.text(
                two_theta_U + 1,
                band_bottom,
                ref_label,
                fontsize=8,
                color=color,
                ha="left",
                va="center",
            )
        else:
            print(f"Warning: Reference pattern '{ref}' not found in df_dict.")

    ax.set_xlabel(r"2$\theta$ (deg)")
    ax.set_ylabel(f"{y_column} (a.u.)")
    ax.set_title("Experimental XRD Data with Reference Patterns")
    ax.set_xlim(two_theta_L, two_theta_U + 10)

    exp_max = XY_data[y_column].max()
    y_upper = exp_max + 10
    y_lower = start_band_top - n_ref * (band_height + spacing) - 5 if n_ref > 0 else -15
    ax.set_ylim(y_lower, y_upper)

    ax.axhline(y=0, color="black", linestyle="-", linewidth=0.8)

    def y_tick_formatter(y, pos):
        return f"{y:.0f}" if y >= 0 else ""

    ax.yaxis.set_major_formatter(mticker.FuncFormatter(y_tick_formatter))

    def filter_ticks(ticks):
        return [tick for tick in ticks if tick >= 0]

    ax.yaxis.set_major_locator(mticker.FixedLocator(filter_ticks(ax.get_yticks())))
    ax.set_xticks(range(two_theta_L, two_theta_U + 1, 10))
    ax.xaxis.set_minor_locator(plt.MultipleLocator(2))

    # Remove top and right spines
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.show()

    # Ensure the save directory exists
    xrd_save_dir = os.path.join(save_dir, "XRD_plots")
    os.makedirs(xrd_save_dir, exist_ok=True)

    # Save the figure properly
    fig.set_size_inches(7, 5)
    fig.savefig(os.path.join(xrd_save_dir, f"XRD_data_style_3.png"), bbox_inches="tight")
    plt.close(fig)  # Close to free memory


# %%
reference_patterns = list(df_dict.keys())
menu_message = "Select one or more reference patterns to overlay:"
selected_refs = multi_select_menu(
    menu_message, reference_patterns
)  # % Let the user choose one or more reference patterns.
print("Selected reference patterns:", selected_refs)
selected_refs_labels = format_chemical_formula(selected_refs)
print(f"selected references (formatted): {selected_refs_labels}")


# % Plot the data with the selected reference patterns:
if len(selected_refs) == 1:
    plot_XY_data_with_selected_references_OG(
        XY_data,
        df_dict,
        selected_refs,
        peak_data,
        two_theta_L,
        two_theta_U,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )
    plot_XY_data_with_selected_references(
        XY_data,
        df_dict,
        selected_refs,
        peak_data,
        two_theta_L,
        two_theta_U,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )
    plot_XY_data_with_selected_references_mini(
        XY_data,
        df_dict,
        selected_refs,
        peak_data,
        two_theta_L,
        two_theta_U,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )
elif len(selected_refs) == 0:
    plot_XY_data_with_selected_references_OG(
        XY_data,
        df_dict,
        selected_refs,
        peak_data,
        two_theta_L,
        two_theta_U,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )
else:
    plot_XY_data_with_selected_references_OG(
        XY_data,
        df_dict,
        selected_refs,
        peak_data,
        two_theta_L,
        two_theta_U,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )
    plot_XY_data_with_selected_references_mini(
        XY_data,
        df_dict,
        selected_refs,
        peak_data,
        two_theta_L,
        two_theta_U,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )


# %%
def plot_individual_peaks(
    XY_data, smoothed_y, peak_data, window=1.5, save_dir="plots", x_column="X", y_column="Y"
):
    """
    Generates individual plots for each detected peak.

    Parameters:
    - XY_data: DataFrame containing 'X' (2Theta) and 'Y_normalized' (intensity)
    - peaks: Indices of detected peaks
    - peak_widths_values: FWHM values of detected peaks
    - left_ips, right_ips: Left and right interpolated positions of FWHM

    Returns:
    - One figure per peak
    """

    for index, row in peak_data.iterrows():
        fig = plt.figure(figsize=(5, 5), dpi=300)

        # Peak position
        peak_x = row["Peak_Position"]
        peak_y = row["Peak_Intensity"]

        Ka2_position = predict_kalpha2_peak(peak_x, lambda1=1.5406, lambda2=1.5444)

        # Vertical
        plt.plot(
            XY_data[x_column],
            smoothed_y,
            color="#05487a",
            linewidth=0.85,
            label="Smoothed data",
        )
        plt.scatter(
            XY_data[x_column], XY_data[y_column], label="Data", color="#152131", s=5
        )

        # Plots peak position vertical line:
        plt.vlines(
            peak_x,
            ymin=0,
            ymax=peak_y,
            color="green",
            alpha=0.5,
            label="Peak Intensity",
        )
        # Plots estimated ka2 position
        plt.axvline(
            Ka2_position,
            ymin=0,
            ymax=0.5 * peak_y,
            linestyle=":",
            linewidth=1,
            label="Kα₂ Peak position",
        )

        # Set axis limits

        plt.xlim(peak_x - window / 2, peak_x + window / 2)
        plt.ylim(0, peak_y + 0.05 * peak_y)

        # Labels and title
        plt.xlabel(r"2$\theta$ (deg)")
        plt.ylabel(y_column)
        plt.title(f"Peak at {peak_x:.2f}°")
        plt.legend(loc="center left", bbox_to_anchor=(1, 0.5), fontsize="small")

        peak_save_dir = os.path.join(save_dir, "peak_plots")
        os.makedirs(peak_save_dir, exist_ok=True)

        # Save the figure in the correct folder
        fig.set_size_inches(5, 5)
        fig.savefig(
            os.path.join(peak_save_dir, f"Peak at {peak_x:.2f}°.png"), bbox_inches="tight"
        )


local_peak_window = 1.5
plot_individual_peaks(
    XY_data,
    smoothed_y,
    peak_data,
    window=local_peak_window,
    save_dir=str(output_dir),
    x_column="X",
    y_column="Normalized Intensity",
)


# %%
def pseudo_voigt(x, A, mu, fwhm, eta, baseline=0):
    """Pseudo-Voigt profile with amplitude A, center mu, FWHM, mixing ratio eta,
    and an added fixed baseline offset.
    """
    sigma = fwhm / (2 * np.sqrt(2 * np.log(2)))  # Gaussian sigma
    gamma = fwhm / 2  # Lorentzian gamma

    gaussian = np.exp(-((x - mu) ** 2) / (2 * sigma**2)) / (sigma * np.sqrt(2 * np.pi))
    lorentzian = gamma / (np.pi * ((x - mu) ** 2 + gamma**2))

    profile = eta * lorentzian + (1 - eta) * gaussian
    # Each individual peak is plotted with the baseline offset.
    return baseline + A * profile / profile.max()


def multi_pseudo_voigt(x, *params, baseline=0):
    """
    Sum of multiple Pseudo-Voigt functions with a fixed baseline offset.

    The free parameters (params) should be arranged as:
        [A1, mu1, fwhm1, eta1, A2, mu2, fwhm2, eta2, ...]
    The fixed baseline is provided via the keyword argument.

    Since each pseudo_voigt call already adds the baseline, the overall sum would
    have the baseline repeated. We correct for this by subtracting (num_peaks - 1) * baseline.
    """
    num_peaks = len(params) // 4
    y = np.zeros_like(x)
    for i in range(num_peaks):
        A, mu, fwhm, eta = params[i * 4 : (i + 1) * 4]
        y += pseudo_voigt(x, A, mu, fwhm, eta, baseline)
    # Correct for repeated addition of the baseline
    y -= (num_peaks - 1) * baseline
    return y


def fit_peaks_pseudo_voigt(
    overlapping_peaks_df, XY_data, position, iteration, save_dir="plots", x_column="X", y_column="Y"
):
    """
    Performs peak deconvolution using Pseudo-Voigt functions and plots the results,
    displaying R² error and the highest peak's parameters.

    Parameters:
      - overlapping_peaks_df: DataFrame with detected overlapping peaks.
      - XY_data: DataFrame with 'X' (2Theta) and 'Y' (intensity) values (already cut to the desired window).
      - position: Position of the main peak.
      - iteration: Iteration number.
      - x_column: Name of the x-data column.
      - y_column: Name of the y-data column.

    Returns:
      - DataFrame with fitted peak parameters.
      - R² of the fit.
    """
    if overlapping_peaks_df is None or overlapping_peaks_df.empty:
        print("No peaks to fit.")
        return pd.DataFrame(
            {
                "Peak_Position": [0],
                "Height": [0],
                "FWHM": [0],
                "Sigma": [0],
                "Gamma": [0],
                "Eta": [0],
            }
        ), 0

    # Extract data from XY_data
    min_x = XY_data[x_column].min()
    max_x = XY_data[x_column].max()
    max_y = XY_data[y_column].max()
    x_data = XY_data[x_column].values
    y_data = XY_data[y_column].values

    # Estimate fixed baseline as the average of the lowest 10% of y values
    percentile = 10  # You can adjust this percentile as needed
    baseline = np.mean(y_data[y_data <= np.percentile(y_data, percentile)])

    num_peaks = len(overlapping_peaks_df)
    initial_params = []

    # Build the initial free parameters: 4 per peak [A, mu, fwhm, eta]
    for _, row in overlapping_peaks_df.iterrows():
        initial_params.extend(
            [
                row["Peak_Intensity"],  # A (peak height)
                row["Peak_Position"],  # mu (center)
                0.1,  # initial FWHM (full width at half maximum)
                0.5,  # initial eta (mixing ratio: 0=Gaussian, 1=Lorentzian)
            ]
        )

    print("Initial parameters:", initial_params)

    # Define bounds for each of the free parameters
    fwhm_min = 0.005
    fwhm_max = 0.8

    lower_bounds = []
    upper_bounds = []
    for _ in range(num_peaks):
        lower_bounds.extend([0, min_x, fwhm_min, 0])
        upper_bounds.extend([max_y, max_x, fwhm_max, 1])

    try:
        # Wrap the multi_pseudo_voigt model in a lambda to inject the fixed baseline.
        popt, pcov = curve_fit(
            lambda x, *params: multi_pseudo_voigt(x, *params, baseline=baseline),
            x_data,
            y_data,
            p0=initial_params,
            bounds=(lower_bounds, upper_bounds),
            maxfev=10000,
        )
    except RuntimeError:
        print(
            f"Fit did not converge for the main peak at position {position:.2f} (iteration {iteration})."
        )
        return pd.DataFrame(
            {
                "Peak_Position": [0],
                "Height": [0],
                "FWHM": [0],
                "Sigma": [0],
                "Gamma": [0],
                "Eta": [0],
            }
        ), 0

    print(f"Fitted parameters: {popt}")
    print(f"Fixed baseline: {baseline}")

    # With the baseline fixed, popt only contains 4 parameters per peak.
    num_peaks = len(popt) // 4
    fitted_peaks = []
    highest_peak = {"Height": 0}

    for i in range(num_peaks):
        A, mu, fwhm, eta = popt[i * 4 : (i + 1) * 4]
        sigma = fwhm / (2 * np.sqrt(2 * np.log(2)))  # Gaussian sigma
        gamma = fwhm / 2  # Lorentzian gamma

        peak_data = {
            "Peak_Position": mu,
            "Height": A,
            "FWHM": fwhm,
            "Sigma": sigma,
            "Gamma": gamma,
            "Eta": eta,
            "Baseline": baseline,  # Fixed baseline value
        }
        fitted_peaks.append(peak_data)
        if A > highest_peak["Height"]:
            highest_peak = peak_data

    # Calculate R² for the overall fit
    y_fit = multi_pseudo_voigt(x_data, *popt, baseline=baseline)
    SS_res = np.sum((y_data - y_fit) ** 2)
    SS_tot = np.sum((y_data - np.mean(y_data)) ** 2)
    R2 = 1 - (SS_res / SS_tot)

    # Generate a fine x-grid for plotting the fit
    x_fine = np.linspace(min_x, max_x, 1000)
    y_fine_fit = multi_pseudo_voigt(x_fine, *popt, baseline=baseline)

    # Begin plotting the results
    fig = plt.figure(figsize=(5, 5), dpi=300)
    plt.scatter(x_data, y_data, label="Experimental Data", color="black", s=5, zorder=2)
    plt.plot(
        x_fine,
        y_fine_fit,
        label=f"Multi-Pseudo-Voigt Fit (R²={R2:.4f})",
        color="#05487a",
        linewidth=1.4,
    )

    # Plot individual Pseudo-Voigt components
    colors = sns.color_palette("magma", num_peaks)
    for i in range(num_peaks):
        A, mu, fwhm, eta = popt[i * 4 : (i + 1) * 4]
        sigma = fwhm / (2 * np.sqrt(2 * np.log(2)))
        gamma = fwhm / 2
        y_component = pseudo_voigt(x_fine, A, mu, fwhm, eta, baseline)
        plt.plot(
            x_fine,
            y_component,
            label=f"Pseudo-Voigt {i + 1}\n(σ:{sigma:.3f}, γ:{gamma:.3f}, FWHM:{fwhm:.3f})",
            color=colors[i],
            linewidth=0.8,
        )

    # Annotate highest peak details
    plt.annotate(
        f"Highest Peak:\nPosition: {highest_peak['Peak_Position']:.2f}°\n"
        f"Intensity: {highest_peak['Height']:.2f}\n"
        f"FWHM: {highest_peak['FWHM']:.4f}\n",
        xy=(1.05, 0.75),
        xycoords="axes fraction",
        fontsize=10,
        bbox=dict(facecolor="white", alpha=0.5),
        ha="left",
    )

    # Annotate Kα₂ peak position (using your external predict_kalpha2_peak function)
    Ka2_position = predict_kalpha2_peak(
        highest_peak["Peak_Position"], lambda1=1.5406, lambda2=1.5444
    )
    plt.vlines(
        highest_peak["Peak_Position"],
        ymin=baseline,
        ymax=baseline + highest_peak["Height"],
        linestyle=":",
        color="green",
        alpha=0.4,
        label="Peak Intensity",
    )

    plt.vlines(
        Ka2_position,
        ymin=baseline,
        ymax=baseline + 0.5 * highest_peak["Height"],
        linestyle=":",
        linewidth=1,
        label="Kα₂ Peak position",
        color="gray",
    )

    plt.hlines(
        y=baseline + 0.5 * highest_peak["Height"],
        xmin=highest_peak["Peak_Position"] - highest_peak["FWHM"] / 2,
        xmax=highest_peak["Peak_Position"] + highest_peak["FWHM"] / 2,
        colors="blue",
        linewidth=0.8,
        label=f"FWHM: {highest_peak['FWHM']:.3f}",
    )

    plt.xlabel(r"2$\theta$ (degrees)")
    plt.ylabel(y_column)
    plt.title(
        f"Pseudo-Voigt Peak Deconvolution in {position:.2f}° (iteration:{iteration})"
    )
    plt.legend(loc="center left", bbox_to_anchor=(1, 0.35), fontsize="small")
    plt.minorticks_on()
    plt.gca().xaxis.set_minor_locator(plt.MultipleLocator(2))
    plt.grid(True, which="both", linestyle=":", linewidth=0.2)
    plt.show()

    deconv_save_dir = os.path.join(save_dir, "deconvolution_plots")
    os.makedirs(deconv_save_dir, exist_ok=True)
    fig.set_size_inches(5, 5)
    fig.savefig(
        os.path.join(
            deconv_save_dir,
            f"Peak deconvolution at {position:.2f}° (iteration={iteration}).png",
        ),
        bbox_inches="tight",
    )

    df_fit = pd.DataFrame(fitted_peaks)
    # Convert degrees to radians
    df_fit["two_theta_rad"] = np.deg2rad(df_fit["Peak_Position"])
    df_fit["theta_rad"] = df_fit["two_theta_rad"] / 2
    df_fit["FWHM_rad"] = np.deg2rad(df_fit["FWHM"])

    shape_factor = 0.9  # Shape factor for Scherrer equation (depends on the crystallographic system)
    wavelength = 1.5406  # X-ray wavelength in Angstroms (Cu Kα1)
    # Scherrer equation
    df_fit["crystallite size"] = (shape_factor * wavelength) / (
        df_fit["FWHM_rad"] * np.cos(df_fit["theta_rad"])
    )
    return df_fit, R2


def check_broad_peak_overlap(df_fit, proximity_threshold=0.1):
    """
    Checks if broad peaks are close to the two main (highest) peaks.

    Parameters:
        df_fit (pd.DataFrame): DataFrame with columns ['Peak_Position', 'FWHM', 'Height']
        proximity_threshold (float): Maximum allowed distance between peaks for them to be considered overlapping.

    Returns:
        bool: True if overlapping broad peaks are found near either of the two main peaks, False otherwise.
    """
    if df_fit.empty or len(df_fit) == 1:
        # No overlap if only one peak or empty.
        return False

    # Sort peaks by height to identify the two highest peaks.
    top_peaks = df_fit.nlargest(2, "Height")

    if len(top_peaks) < 2:
        # If there's only one peak, fallback to checking the single peak.
        main_peak_positions = top_peaks["Peak_Position"].tolist()
    else:
        main_peak_positions = top_peaks["Peak_Position"].tolist()

    # Identify broad peaks (peaks with FWHM above average or some threshold).
    mean_FWHM = df_fit["FWHM"].mean()
    broad_peaks = df_fit[df_fit["FWHM"] > mean_FWHM]
    print(f"Broad peaks still detected:")
    print(broad_peaks)

    if broad_peaks.empty:
        return False  # No broad peaks to check.

    # Check if any broad peaks are within proximity of the top two peaks.
    for _, row in broad_peaks.iterrows():
        peak_position = row["Peak_Position"]

        for main_peak_position in main_peak_positions:
            distance_to_main = abs(peak_position - main_peak_position)
            if distance_to_main <= proximity_threshold:
                print(
                    f"Broad peak at {peak_position:.2f} overlaps with peak at {main_peak_position:.2f} (distance = {distance_to_main:.2f})."
                )
                return True

    return False


# %%
total_n_peaks = len(peak_data)
# The values of local window and max_n_peaks are empirically determined and can be considered magic numbers that make the code work
if 35 < total_n_peaks:
    local_peak_window = 4  # Larger window may improve fit of larger number of peaks
    max_n_peaks = 12
elif 10 < total_n_peaks <= 35:
    local_peak_window = 2.8  # Larger window may improve fit of moderate number of peaks
    max_n_peaks = 8
else:
    local_peak_window = 2  # Default window size for smaller number of peaks
    max_n_peaks = 4

print(f">>Total number of peaks detected {len(peak_data)}.")
print(f">>Peak window size for deconvolution {local_peak_window}.")
print(f">>The maximum number of peaks to be detected per window is {max_n_peaks}.")

# Sensitivity settings for peak detection
# Higher sensitivity = fewer peaks, lower sensitivity = more peaks
# These sensitiivty values are empirically determined and can be considered magic numbers that make the code work
local_sensitivity = 0.75
local_sensitivity_low_theta = 0.45  # Lower sensitivity for low-angle peaks

# Initialize df_all_fits to store all fits across all peaks
df_all_fits = pd.DataFrame()

# More magic numbers that empirically work well for almost all powder XRD data I have tested
# -------------------------------------------
max_FWHM_threshold = 0.4  # Above this threshold, peaks will be removed because they are too broad and are artifacts of deconvolution
proximity_factor = 6  # A broad peak may appear only if it located a distance at least 5.5 times the FWHM of the highest peak away from the highest two peaks
step_size_sensitivity_increments = 0.15  # Sensitivity will be increased by this amount if more than max_n_peaks peaks are detected
R2_lower_threshold = 0.80  # If R² is below this threshold, stop peak removal because data too noisy to fit
R2_upper_threshold = 0.98  # If R² is above this threshold, stop peak removal because fit is super good to be true. I will take this
two_theta_threshold = (
    70  # If 2Theta is below this threshold, use a lower sensitivity to detect peaks
)
# -------------------------------------------

# Iterate over each peak and perform peak deconvolution
for index, position in enumerate(peak_data["Peak_Position"]):
    # Remove XYdata that is not in the window of interest
    XY_window = window_maker(
        XY_data,
        position,
        window=local_peak_window,
        x_column="X",
        y_column="Normalized Intensity",
    )  # Larger window may improve fit
    print(
        f" --------------------------- {index + 1}/{total_n_peaks} --------------------- "
    )
    print(
        f">> Begining analysis of peak {index + 1}/{total_n_peaks} located in: {position:.2f}"
    )
    print(f">> XY_window of peak in {position:.2f}")
    print(XY_window)

    if (
        XY_window["X"].max() < two_theta_threshold
    ):  # If 2Theta is below this threshold, use a lower sensitivity to detect peaks
        current_sensitivity = local_sensitivity_low_theta
    else:
        current_sensitivity = local_sensitivity

    noise_iteration_complete = (
        False  # Ensure that no more than max_n_peaks peaks are detected
    )
    iteration_complete = False

    max_sensitivity_iterations = 50
    sensitivity_iteration_count = 0

    print(
        f"---------------------- COUNTING OVERLAPPING PEAKS AROUND {position:.2f}: ------------------------"
    )
    # Loop to detect peaks until an acceptable number is found (max_n_peaks)
    # Begin with supper low sensitivity and increase it until the number of peaks is below max_n_peaks
    while not noise_iteration_complete:
        sensitivity_iteration_count += 1
        if sensitivity_iteration_count > max_sensitivity_iterations:
            print(f"Warning: sensitivity tuning reached max iterations ({max_sensitivity_iterations}). Proceeding with current sensitivity.")
            break
        df_overlap = adaptive_peak_detection(
            XY_window,
            sensitivity=current_sensitivity,
            x_column="X",
            y_column="Normalized Intensity",
        )

        print(f"current local sensitivity: {current_sensitivity:.2f}")
        print(f"number of peaks detected: {len(df_overlap)}")

        if len(df_overlap) <= max_n_peaks:
            noise_iteration_complete = True

        else:
            print(
                f"Warning: More than {max_n_peaks} peaks detected ({len(df_overlap)} peaks) around {position:.2f}°."
            )
            print(
                f"Trying again with higher sensitivity ({current_sensitivity} += 0.15)"
            )
            current_sensitivity += step_size_sensitivity_increments
    print(
        f"---------------------- BEGINNING PEAK DECONVOLUTION AROUND {position:.2f}: ------------------------"
    )

    iteration = 1  # Track how many times the loop runs (for debugging/logging)
    # Initial peak fit using Pseudo-Voigt profiles
    df_fit, R2 = fit_peaks_pseudo_voigt(
        df_overlap,
        XY_window,
        position,
        iteration,
        save_dir=str(output_dir),
        x_column="X",
        y_column="Normalized Intensity",
    )

    # Calculate initial threshold
    # min_FWHM = df_fit['FWHM'].min() # legacy/unused attempt to calculate threshold dynamiccaly, didnot work well
    # mean_FWHM = df_fit['FWHM'].mean() # # legacy/unused attempt to calculate threshold dynamiccaly, didnot work well
    # threshold = (mean_FWHM + 2 * min_FWHM)/2 # # legacy/unused attempt to calculate threshold dynamiccaly, didnot work well
    # too complicated to find magic numbers for a dynamic threshold, so I will use a fixed threshold

    # Static threshold for peak removal (empirical)
    threshold = max_FWHM_threshold  # % Above this threshold, peaks will be removed because they are too broad and are artifacts of deconvolution
    print(f"Initial threshold for peak removal: {threshold:.2f}")

    # This next while loop iteratively remove broad peaks until all peaks are below threshold

    while (df_fit["FWHM"] >= threshold).any():
        print(
            f">> Iteration {iteration}: One or more peaks have FWHM larger than threshold ({threshold:.2f})."
        )
        print(f">> Current fit results around position {position:.2f}:")
        print(df_fit)

        if R2_upper_threshold < R2:
            print(
                f">> Local Global Fit R² = {R2:.4f} is super good, stopping peak removal."
            )
            break

        if R2 <= R2_lower_threshold:
            print(
                f">> Local Global Fit R² = {R2:.4f} too low, stopping peak removal. Data too noisy to fit. Sorry :("
            )
            break

        # Identify main peak (highest intensity) to calculate proximity threshold
        highest_peak_row = df_fit.loc[df_fit["Height"].idxmax()]
        highest_peak_FWHM = highest_peak_row[
            "FWHM"
        ]  # Extract the FWHM of the highest peak
        proximity_threshold = proximity_factor * highest_peak_FWHM  # %

        # Check for broad peaks overlapping the main peak
        if (
            check_broad_peak_overlap(df_fit, proximity_threshold=proximity_threshold)
            == False
        ):
            print(
                f">> No broad overlapping peaks found around main peak, stopping peak removal."
            )
            break

        # Filter out peaks with excessive FWHM
        df_fit = df_fit[df_fit["FWHM"] < threshold].copy()
        print(f">> The following peaks are below the threshold: {threshold:.2f}.")
        print(df_fit)

        if df_fit.empty:
            print(
                f">> All peaks removed at position {position:.2f}, stopping refinement."
            )
            break

        # Prepare the new df_overlap for the next iteration
        df_overlap_after_remove = (
            df_fit[["Peak_Position", "Height"]]
            .rename(
                columns={"Peak_Position": "Peak_Position", "Height": "Peak_Intensity"}
            )
            .reset_index(drop=True)
        )

        print(f">>   New iteration with refined peaks:")
        print(df_overlap_after_remove)

        # Refit with the reduced peak list without broad peaks
        iteration += 1
        df_fit, R2 = fit_peaks_pseudo_voigt(
            df_overlap_after_remove,
            XY_window,
            position,
            iteration,
            save_dir=str(output_dir),
            x_column="X",
            y_column="Normalized Intensity",
        )

        # Recalculate threshold for the next iteration (legacy/unused attempt to calculate threshold dynamiccaly, didnot work well)
        # min_FWHM = df_fit['FWHM'].min()
        # mean_FWHM = df_fit['FWHM'].mean()

    # Final output after refinement
    print(
        f">> Final refined peak deconvolution around peak {index + 1}/{total_n_peaks} located in {position:.2f}:"
    )
    print(df_fit)
    print(
        f"-------------------- END OF DECONVOLUTION AROUND {position:.2f} -----------\n\n"
    )

    # Append final fit results to global DataFrame
    df_all_fits = pd.concat([df_all_fits, df_fit], ignore_index=True)
# %%
# Post-processing and visualization
df_all_fits.rename(
    columns={"Height": "Peak_Intensity"}, inplace=True
)  # Rename 'Height' to 'Intensity' for consistency
df_all_fits = df_all_fits[
    (df_all_fits["Peak_Intensity"] > 2)
].copy()  # Remove very low intensity peaks
# plot_XY_data_w_peak_detection(XY_data, df_all_fits, windows, y_column='Y_Normalized')

# Export fit results to CSV
results_csv_path = Path("data/output") / f"{session_id}_fit_results.csv"
Path("data/output").mkdir(parents=True, exist_ok=True)
df_all_fits.to_csv(results_csv_path, index=False)
print(f"Fit results saved to: {results_csv_path}")

# %%
print("\n\n")
print("--------- END OF THE PROGRAM ---------")
print("--------- THANK YOU FOR USING THIS POWDER XRD ANALYSIS TOOL :) ---------")

# %%
