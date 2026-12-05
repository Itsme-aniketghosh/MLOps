from kfp import dsl
from kfp import compiler
from kfp.dsl import (Input, Output, Dataset, Model, Metrics, ClassificationMetrics, Markdown)

INTENT = {
    "VENTURE": "to start a business",
    "EDUCATION": "for an education",
    "PERSONAL": "for 'personal reasons'",
    "MEDICAL": "for medical bills",
    "HOMEIMPROVEMENT": "to fix up the house",
    "DEBTCONSOLIDATION": "to pay off debt with more debt",
}

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["numpy", "pandas", "loguru"])
def load_data(
    data_url: str,
    data_size: int,
    credit_risk_dataset: Output[Dataset]):

    '''
    Downloads credit_risk_dataset.csv file and generates
    additional synthetic data for benchmarking and testing purposes.

    Input Parameters
    ----------------
    data_url : str
        url where the dataset is hosted
    data_size : int
        size of final dataset desired, default 1M rows

    Output Artifacts
    ----------------
    credit_risk_dataset : Dataset
        data that has been synthetically augmented or loaded from URL provided
    '''

    import numpy as np
    import pandas as pd
    from loguru import logger

    logger.info("Loading csv from {}", data_url)
    data = pd.read_csv(data_url)
    logger.info("Done!")

    # number of rows to generate
    if data_size < data.shape[0]:
        pass
    else:
        logger.info("Generating {:,} rows of data...", data_size)
        repeats = data_size // len(data)
        data = data.loc[np.repeat(data.index.values, repeats + 1)]
        data = data.iloc[:data_size]

        person_age = data["person_age"].values + np.random.randint(
            -1, 1, size=len(data)
        )
        person_income = data["person_income"].values + np.random.normal(
            0, 10, size=len(data)
        )
        person_emp_length = data[
            "person_emp_length"
        ].values + np.random.randint(-1, 1, size=len(data))
        loan_amnt = data["loan_amnt"].values + np.random.normal(
            0, 5, size=len(data)
        )
        loan_int_rate = data["loan_int_rate"].values + np.random.normal(
            0, 0.2, size=len(data)
        )
        loan_percent_income = data["loan_percent_income"].values + (
            np.random.randint(0, 100, size=len(data)) / 1000
        )
        cb_person_cred_hist_length = data[
            "cb_person_cred_hist_length"
        ].values + np.random.randint(0, 2, size=len(data))

        perturb_idx = np.random.rand(len(data)) > 0.1
        random_values = np.random.choice(
            data["person_home_ownership"].unique(), len(data)
        )
        person_home_ownership = np.where(
            perturb_idx, data["person_home_ownership"], random_values
        )
        perturb_idx = np.random.rand(len(data)) > 0.1
        random_values = np.random.choice(
            data["loan_intent"].unique(), len(data)
        )
        loan_intent = np.where(perturb_idx, data["loan_intent"], random_values)
        perturb_idx = np.random.rand(len(data)) > 0.1
        random_values = np.random.choice(
            data["loan_grade"].unique(), len(data)
        )
        loan_grade = np.where(perturb_idx, data["loan_grade"], random_values)
        perturb_idx = np.random.rand(len(data)) > 0.1
        random_values = np.random.choice(
            data["cb_person_default_on_file"].unique(), len(data)
        )
        cb_person_default_on_file = np.where(
            perturb_idx, data["cb_person_default_on_file"], random_values
        )
        data = pd.DataFrame(
            list(
                zip(
                    person_age,
                    person_income,
                    person_home_ownership,
                    person_emp_length,
                    loan_intent,
                    loan_grade,
                    loan_amnt,
                    loan_int_rate,
                    data["loan_status"].values,
                    loan_percent_income,
                    cb_person_default_on_file,
                    cb_person_cred_hist_length,
                )
            ),
            columns = data.columns,
        )

        data = data.drop_duplicates()
        assert len(data) == data_size
        data.reset_index(drop = True)

    data.to_csv(credit_risk_dataset.path, index = None)

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["pandas", "loguru"])
def data_detective(
    raw_data: Input[Dataset],
    drop_junk: bool,
    intents: dict,
    clean_data: Output[Dataset],
    case_file: Output[Markdown],
    detective_metrics: Output[Metrics]):

    '''
    Catches impossible applicants before they reach the model, roasts them
    in a Markdown case file, and drops them when drop_junk is True.
    '''

    import pandas as pd
    from loguru import logger

    data = pd.read_csv(raw_data.path)

    too_old = data.person_age > 100
    worked_before_born = data.person_emp_length > data.person_age - 14
    bad_math = (data.loan_amnt / data.person_income - data.loan_percent_income).abs() > 0.05
    clones = data.duplicated()
    junk = too_old | worked_before_born | bad_math | clones
    # odd but possible, so roasted and kept
    rich = (data.person_income >= 1_000_000) & ~junk

    def wants(r):
        return f"earns ${r.person_income:,.0f}, wants ${r.loan_amnt:,.0f} {intents.get(r.loan_intent, r.loan_intent)}"

    lines = ["# Case file: impossible applicants", "",
             f"Inspected {len(data):,} rows and flagged {junk.sum():,} ({junk.mean():.2%}).", "",
             f"## Older than 100 ({too_old.sum()})"]
    for _, r in data[too_old].iterrows():
        joke = "At that income, you are the bank." if r.person_income >= 1_000_000 else "Never too late, apparently."
        lines.append(f"- Age {r.person_age}, {wants(r)}. {joke}")

    lines += ["", f"## Worked longer than they've been alive ({worked_before_born.sum()})"]
    for _, r in data[worked_before_born].iterrows():
        lines.append(f"- Age {r.person_age} with {r.person_emp_length:.0f} years of work experience. "
                     f"Started working {r.person_emp_length - r.person_age:.0f} years before being born.")

    lines += ["", f"## The math doesn't add up ({bad_math.sum()})",
              "loan_amnt / person_income doesn't match their own loan_percent_income. Even the spreadsheet is lying."]
    for _, r in data[bad_math].head(3).iterrows():
        lines.append(f"- ${r.loan_amnt:,.0f} / ${r.person_income:,.0f} = {r.loan_amnt / r.person_income:.2f}, "
                     f"but the row says {r.loan_percent_income:.2f}.")

    lines += ["", f"## Clones ({clones.sum()})",
              f"{clones.sum()} rows are exact copies of another applicant. Copy-paste is not a credit history, "
              "and duplicates can land in both the train and test sets."]

    lines += ["", f"## Suspicious but legal ({rich.sum()}, kept)"]
    for _, r in data[rich].iterrows():
        lines.append(f"- Age {r.person_age}, {wants(r)}. Kept, but we have questions.")

    if drop_junk:
        data = data[~junk]
    lines += ["", f"**{'Dropped' if drop_junk else 'Kept (drop_junk is off)'}: {junk.sum():,} rows. "
              f"{len(data):,} rows go on to training.**"]
    logger.info("Flagged {} of {} rows, drop_junk={}", junk.sum(), len(junk), drop_junk)

    data.to_csv(clean_data.path, index = False)
    with open(case_file.path, "w") as f:
        f.write("\n".join(lines))
    detective_metrics.log_metric("rows_inspected", len(junk))
    detective_metrics.log_metric("rows_flagged", int(junk.sum()))
    detective_metrics.log_metric("rows_to_training", len(data))

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["pandas", "scikit-learn", "loguru"])
def create_train_test_set(
    data: Input[Dataset],
    x_train_data: Output[Dataset],
    y_train_data: Output[Dataset],
    x_test_data: Output[Dataset],
    y_test_data: Output[Dataset]):

    '''
    Creates 75:25 split of input dataset for model evaluation.

    Input Artifacts
    ---------------
    data : Dataset
        dataset that has been synthetically augmented by the load_data() function

    Output Artifacts
    ----------------
    x_train_data : Dataset
        training features, 75% of original dataset
    y_train_data : Dataset
        training labels of target variable, loan_status
    x_test_data : Dataset
        test features, 25% of original dataset
    y_test_data : Dataset
        test labels of target variable, loan_status
    '''

    import pandas as pd
    from loguru import logger
    from sklearn.model_selection import train_test_split

    data = pd.read_csv(data.path)

    logger.info("Creating training and test sets...")
    train, test = train_test_split(data, test_size = 0.25, random_state = 0)

    X_train = train.drop(["loan_status"], axis = 1)
    y_train = train["loan_status"]

    X_test = test.drop(["loan_status"], axis = 1)
    y_test = test["loan_status"]

    logger.info("Training and test sets created.\n" \
                "X_train size: {}, y_train size: {}\n" \
                "X_test size: {}, y_test size: {}",
                X_train.shape, y_train.shape, X_test.shape, y_test.shape)

    X_train.to_csv(x_train_data.path, index = False)
    y_train.to_csv(y_train_data.path, index = False, header = None)
    X_test.to_csv(x_test_data.path, index = False)
    y_test.to_csv(y_test_data.path, index = False, header = None)

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["pandas", "scikit-learn"])
def preprocess_features(
    x_train: Input[Dataset],
    x_test: Input[Dataset],
    x_train_processed: Output[Dataset],
    x_test_processed: Output[Dataset]):

    '''
    Performs data preprocessing of training and test features.

    Input Artifacts
    ---------------
    x_train : Dataset
        original unprocessed training features
    x_test : Dataset
        original unprocessed test features

    Output Artifacts
    ----------------
    x_train_processed : Dataset
        processed and scaled training features
    x_test_processed : Dataset
        processed and scaled test features
    '''

    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, PowerTransformer

    X_train = pd.read_csv(x_train.path)
    X_test = pd.read_csv(x_test.path)

    num_imputer = Pipeline(steps=[("imputer", SimpleImputer(strategy = "median"))])
    pow_transformer = PowerTransformer()
    cat_transformer = OneHotEncoder(handle_unknown = "ignore")
    preprocessor = ColumnTransformer(
        transformers = [
            (
                "num",
                num_imputer,
                [
                    "loan_int_rate",
                    "person_emp_length",
                    "cb_person_cred_hist_length",
                ],
            ),
            (
                "pow",
                pow_transformer,
                ["person_age", "person_income", "loan_amnt", "loan_percent_income"],
            ),
            (
                "cat",
                cat_transformer,
                [
                    "person_home_ownership",
                    "loan_intent",
                    "loan_grade",
                    "cb_person_default_on_file",
                ],
            ),
        ],
        remainder="passthrough",
    )

    preprocess = Pipeline(steps = [("preprocessor", preprocessor)])

    X_train = pd.DataFrame(preprocess.fit_transform(X_train))
    X_test = pd.DataFrame(preprocess.transform(X_test))

    X_train.to_csv(x_train_processed.path, index = False, header = None)
    X_test.to_csv(x_test_processed.path, index = False, header = None)

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["pandas", "xgboost", "joblib", "loguru"])
def train_xgboost_model(
    x_train: Input[Dataset],
    y_train: Input[Dataset],
    xgb_model: Output[Model]):

    '''
    Trains an XGBoost classification model.

    Input Artifacts
    ---------------
    x_train : Dataset
        processed and scaled training features
    y_train : Dataset
        training labels of target variable, loan_status

    Output Artifacts
    ----------------
    xgb_model : Model
        trained XGBoost model
    '''

    import joblib
    import pandas as pd
    import xgboost as xgb
    from loguru import logger

    X_train = pd.read_csv(x_train.path, header = None)
    y_train = pd.read_csv(y_train.path, header = None)

    dtrain = xgb.DMatrix(X_train.values, y_train.values)

    params = {
        "objective": "binary:logistic",
        "eval_metric": "logloss",
        "nthread": 4,  # num_cpu
        "tree_method": "hist",
        "learning_rate": 0.02,
        "max_depth": 10,
        "min_child_weight": 6,
        "n_jobs": 4,  # num_cpu,
        "verbosity": 1
    }

    # train XGBoost model
    logger.info("Training XGBoost model...")
    clf = xgb.train(params = params,
                    dtrain = dtrain,
                    num_boost_round = 500)

    with open(xgb_model.path, "wb") as file_writer:
        joblib.dump(clf, file_writer)

@dsl.component(
        base_image="python:3.10",
        # daal4py now ships inside scikit-learn-intelex; the standalone package stopped at 2024.7
        packages_to_install=["scikit-learn-intelex", "joblib", "loguru", "xgboost"])
def convert_xgboost_to_daal4py(
    xgb_model: Input[Model],
    daal4py_model: Output[Model]):

    '''
    Converts XGBoost model to inference-optimized daal4py classifier.

    Input Artifacts
    ---------------
    xgb_model : Model
        trained XGBoost classifier

    Output Artifacts
    ----------------
    daal4py_model : Model
        inference-optimized daal4py classifier
    '''

    import daal4py as d4p
    import joblib
    from loguru import logger

    with open(xgb_model.path, "rb") as file_reader:
        clf = joblib.load(file_reader)

    logger.info("Converting XGBoost model to Daal4py...")
    # get_gbt_model_from_xgboost was removed from daal4py; convert_model replaces it
    daal_model = d4p.mb.convert_model(clf)
    logger.info("Done!")

    with open(daal4py_model.path, "wb") as file_writer:
        joblib.dump(daal_model, file_writer)

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["scikit-learn-intelex", "pandas", "joblib", "xgboost"])
def daal4py_inference(
    x_test: Input[Dataset],
    y_test: Input[Dataset],
    daal4py_model: Input[Model],
    prediction_data: Output[Dataset],
    report: Output[Dataset],
    metrics: Output[Metrics]
):

    '''
    Computes predictions using the inference-optimized daal4py classifier
    and evaluates model performance.

    Input Artifacts
    ---------------
    x_test : Dataset
        processed and scaled test features
    y_test : Dataset
        test labels of target variable, loan_status
    daal4py_model : Model
        inference-optimized daal4py classifier

    Output Artifacts
    ----------------
    prediction_data : Dataset
        dataset containing true test labels and predicted probabilities
    report : Dataset
        summary of the precision, recall, F1 score for each class
    metrics : Metrics
        scalar classification metrics containing the model's AUC and accuracy
    '''

    import joblib
    import pandas as pd

    from sklearnex import patch_sklearn
    patch_sklearn()
    from sklearn.metrics import roc_auc_score, accuracy_score, classification_report

    X_test = pd.read_csv(x_test.path, header = None)
    y_test = pd.read_csv(y_test.path, header = None)

    with open(daal4py_model.path, "rb") as file_reader:
        daal_model = joblib.load(file_reader)

    # the converted GBTDAALModel predicts directly
    y_prob = daal_model.predict_proba(X_test)[:, 1]
    y_pred = daal_model.predict(X_test).astype(int)

    results = classification_report(
        y_test, y_pred,
        target_names = ["Non-Default", "Default"],
        output_dict = True
    )
    results = pd.DataFrame(results).transpose()
    results.to_csv(report.path)

    auc = roc_auc_score(y_test, y_prob)
    metrics.log_metric('AUC', auc)

    accuracy = (accuracy_score(y_test, y_pred)*100)
    metrics.log_metric('Accuracy', accuracy)

    predictions = pd.DataFrame({'y_test': y_test.values.flatten(),
                                'y_prob': y_prob})
    predictions.to_csv(prediction_data.path, index = False)

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["numpy", "pandas", "scikit-learn",
                             "scikit-learn-intelex"])
def plot_roc_curve(
    predictions: Input[Dataset],
    class_metrics: Output[ClassificationMetrics]
):

    '''
    Function to plot Receiver Operating Characteristic (ROC) curve.

    Input Artifacts
    ---------------
    predictions : Dataset
        dataset containing true test labels and predicted probabilities

    Output Artifacts
    ----------------
    class_metrics : ClassificationMetrics
        classification metrics containing fpr, tpr, and thresholds
    '''

    import pandas as pd
    from numpy import inf

    from sklearnex import patch_sklearn
    patch_sklearn()
    from sklearn.metrics import roc_curve

    prediction_data = pd.read_csv(predictions.path)

    fpr, tpr, thresholds = roc_curve(
        y_true = prediction_data['y_test'],
        y_score = prediction_data['y_prob'],
        pos_label = 1)
    thresholds[thresholds == inf] = 0

    class_metrics.log_roc_curve(fpr, tpr, thresholds)

@dsl.component(
        base_image="python:3.10",
        packages_to_install=["pandas"])
def wall_of_shame(
    x_test: Input[Dataset],
    predictions: Input[Dataset],
    top_n: int,
    intents: dict,
    wall: Output[Markdown]):

    '''
    Roasts the riskiest test-set applicant for each loan purpose, using their
    real numbers, then lists the top_n applicants the model was most sure would
    default who paid it back anyway.
    '''

    import pandas as pd

    # same row order: preprocessing and inference keep x_test's order
    X = pd.read_csv(x_test.path).reset_index(drop = True)
    preds = pd.read_csv(predictions.path)
    X["risk"] = preds["y_prob"].values
    X["defaulted"] = preds["y_test"].values

    def roast(r):
        roasts = []
        if r.loan_percent_income >= 0.4:
            roasts.append(f"Borrowing {r.loan_percent_income:.0%} of their annual income.")
        if r.loan_amnt > r.person_income:
            roasts.append("Asking for more than they earn in a year.")
        if r.loan_int_rate >= 18:
            roasts.append(f"At {r.loan_int_rate:.1f}% interest, even a loan shark would wince.")
        if r.loan_grade in ("E", "F", "G"):
            roasts.append(f"Loan grade {r.loan_grade}. The alphabet is running out of patience.")
        if r.cb_person_default_on_file == "Y":
            roasts.append("Has defaulted before and came back for more.")
        if not roasts:
            roasts.append("Nothing obviously wrong. The model just has a bad feeling.")
        verdict = "The model was right: they defaulted." if r.defaulted == 1 else "Plot twist: they paid it back."
        return [f"### {r.risk:.2%} chance of default",
                f"Age {r.person_age:.0f}, earns ${r.person_income:,.0f}, wants ${r.loan_amnt:,.0f} "
                f"{intents.get(r.loan_intent, r.loan_intent)}.", ""] + [f"- {x}" for x in roasts] + [f"- **{verdict}**", ""]

    lines = ["# Wall of Shame", "", "## Riskiest applicant for each loan purpose", ""]
    for _, r in X.sort_values("risk", ascending = False).drop_duplicates("loan_intent").iterrows():
        lines += roast(r)
    lines += ["## Plot twists",
              f"The {top_n} applicants the model was most sure would default, who paid it back anyway.", ""]
    for _, r in X[X.defaulted == 0].nlargest(top_n, "risk").iterrows():
        lines += roast(r)

    with open(wall.path, "w") as f:
        f.write("\n".join(lines))

@dsl.pipeline
def model_pipeline(
    data_url: str,
    data_size: int = 0,
    drop_junk: bool = True,
    shame_top_n: int = 5):

    load_data_op = load_data(
        data_url = data_url, data_size = data_size
    )

    data_detective_op = data_detective(
        raw_data = load_data_op.outputs['credit_risk_dataset'],
        drop_junk = drop_junk,
        intents = INTENT
    )

    create_train_test_set_op = create_train_test_set(
        data = data_detective_op.outputs['clean_data']
    )

    preprocess_features_op = preprocess_features(
        x_train = create_train_test_set_op.outputs['x_train_data'],
        x_test = create_train_test_set_op.outputs['x_test_data']
    )

    train_xgboost_model_op = train_xgboost_model(
        x_train = preprocess_features_op.outputs['x_train_processed'],
        y_train = create_train_test_set_op.outputs['y_train_data']
    )

    convert_xgboost_to_daal4py_op = convert_xgboost_to_daal4py(
        xgb_model = train_xgboost_model_op.outputs['xgb_model']
    )

    daal4py_inference_op = daal4py_inference(
        x_test = preprocess_features_op.outputs['x_test_processed'],
        y_test = create_train_test_set_op.outputs['y_test_data'],
        daal4py_model = convert_xgboost_to_daal4py_op.outputs['daal4py_model']
    )

    plot_roc_curve_op = plot_roc_curve(
        predictions = daal4py_inference_op.outputs['prediction_data']
    )

    wall_of_shame_op = wall_of_shame(
        x_test = create_train_test_set_op.outputs['x_test_data'],
        predictions = daal4py_inference_op.outputs['prediction_data'],
        top_n = shame_top_n,
        intents = INTENT
    )

if __name__ == '__main__':
    # Compiling the pipeline
    compiler.Compiler().compile(
        pipeline_func = model_pipeline,
        package_path = 'model_pipeline.yaml')